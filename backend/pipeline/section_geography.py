"""TIGER joins and Geofabrik .poly ingestion (no downloads or serving state)."""
import json
import math
from pathlib import Path

import geopandas as gpd
import numpy as np
from shapely.affinity import affine_transform
from shapely.geometry import LineString, Point, Polygon, MultiPolygon, mapping
from shapely.ops import unary_union
from shapely.strtree import STRtree

from core.section_config import STATE_CODES, COVERAGE_SIMPLIFY_DEGREES


class Counties:
    def __init__(self, path):
        frame = gpd.read_file(path).to_crs(4326)
        self.geometries = list(frame.geometry)
        self.tree = STRtree(self.geometries)
        self.records = {str(r.GEOID): {'name': r.NAME, 'state': STATE_CODES[str(r.STATEFP)]}
                        for r in frame.itertuples()}
        self.ids = [str(v) for v in frame.GEOID]
        self.records['00000'] = {'name': 'Unknown', 'state': 'US'}

    def intervals(self, coords, metric):
        line = LineString(metric)
        origin = coords[0]
        scale = math.cos(math.radians(float(np.mean(coords[:, 1]))))
        sx, sy = math.pi/180*6371008.8*scale, math.pi/180*6371008.8
        candidates = sorted(self.tree.query(LineString(coords)))
        polygons = [(self.ids[i], affine_transform(self.geometries[i],
                      [sx, 0, 0, sy, -origin[0]*sx, -origin[1]*sy])) for i in candidates]
        for fips, poly in polygons:
            if poly.covers(line):
                return [(0., line.length, fips)]
        # Segment-wise overlay preserves traversal distance on loops/retraces.
        # Simple paths can overlay in one operation without repeated projections.
        pieces = [line] if line.is_simple else [LineString([a,b]) for a,b in zip(metric,metric[1:]) if np.linalg.norm(b-a)>1e-9]
        result, offset = [], 0.
        for piece in pieces:
            positions = [0., piece.length]
            for _, poly in polygons:
                hit = piece.intersection(poly.boundary)
                stack = [hit]
                while stack:
                    item = stack.pop()
                    if item.is_empty:
                        continue
                    if hasattr(item, 'geoms'):
                        stack.extend(item.geoms)
                    elif item.geom_type == 'Point':
                        positions.append(piece.project(item))
                    elif item.geom_type == 'LineString':
                        positions.extend(piece.project(Point(p)) for p in (item.coords[0], item.coords[-1]))
            positions = sorted(set(positions))
            for a,b in zip(positions,positions[1:]):
                if b-a <= 1e-7:
                    continue
                middle = piece.interpolate((a+b)/2)
                fips = next((f for f,p in polygons if p.covers(middle)), '00000')
                if result and result[-1][2] == fips:
                    result[-1] = (result[-1][0], offset+b, fips)
                else:
                    result.append((offset+a,offset+b,fips))
            offset += piece.length
        return result


def coverage_from_poly(path, output):
    lines = iter(Path(path).read_text().splitlines())
    name = next(lines).strip()
    if name.lower() in ('none',''):
        name = Path(path).stem
    shells, holes = [], []
    for header in lines:
        header = header.strip()
        if not header:
            continue
        if header == 'END':
            break
        ring = []
        for line in lines:
            if line.strip() == 'END':
                break
            ring.append(tuple(map(float, line.split())))
        (holes if header.startswith('!') else shells).append(Polygon(ring))
    if not shells:
        raise ValueError('No polygon rings in Geofabrik poly')
    geometry = unary_union(shells).difference(unary_union(holes)).simplify(COVERAGE_SIMPLIFY_DEGREES,preserve_topology=True)
    if geometry.is_empty or not geometry.is_valid:
        raise ValueError('Invalid coverage geometry')
    feature = {'type':'Feature','properties':{'name':name,'source':'Geofabrik .poly'},'geometry':mapping(geometry)}
    Path(output).write_text(json.dumps(feature,separators=(',',':'))+'\n')
    return feature
