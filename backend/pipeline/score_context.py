"""Attach full-export junction context and stored display geometry to P2 scores."""
import json
import math
from pathlib import Path
import sqlite3

import numpy as np
from shapely import wkb

from core import score_config as cfg
from core.turn_score import metric_points, score_metric


class JunctionIndex:
    def __init__(self, path):
        self.conn = sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro', uri=True)
        self.source = json.loads(self.conn.execute("select value from metadata where key='source'").fetchone()[0])

    def close(self):
        self.conn.close()

    def flags(self, way_id):
        row = self.conn.execute('select highway,oneway from way_flags where way_id=?', (int(way_id),)).fetchone()
        if row is None:
            raise ValueError(f'Source way {way_id} is absent from full topology index')
        return row

    def nearby(self, events, origin, scale):
        points = {}
        for event in events:
            x, y = event['point']
            lon = origin[0]+math.degrees(x/(6371008.8*scale))
            lat = origin[1]+math.degrees(y/6371008.8)
            dx = math.degrees(cfg.JUNCTION_EXCLUSION_M/(6371008.8*scale))
            dy = math.degrees(cfg.JUNCTION_EXCLUSION_M/6371008.8)
            rows = self.conn.execute('select id,lon,lat from junctions where lon between ? and ? and lat between ? and ?',
                                     (lon-dx, lon+dx, lat-dy, lat+dy))
            for node, longitude, latitude in rows:
                points[node] = [math.radians(longitude-origin[0])*6371008.8*scale,
                                math.radians(latitude-origin[1])*6371008.8]
        return list(points.values())


def score_record(row, index):
    coords = np.asarray(wkb.loads(row['geometry']).coords, dtype=float)
    projected = metric_points(coords)
    origin = coords[0]
    scale = math.cos(math.radians(float(np.mean(coords[:, 1]))))
    source = json.loads(row['properties'])['way_attributes']
    total_source = sum(w['length_m'] for w in source)
    physical_length = float(np.sum(np.hypot(*np.diff(projected, axis=0).T)))
    spans, offset = [], 0.0
    for way in source:
        highway, oneway = index.flags(way['way_id'])
        end = offset+way['length_m']/total_source*physical_length
        spans.append({'start_m': offset, 'end_m': end, 'way_id': way['way_id'],
                      'highway': highway, 'oneway': oneway})
        offset = end
    result = score_metric(projected, source_spans=spans,
                          junction_lookup=lambda events: index.nearby(events, origin, scale))
    # Secondary FD can be large on loops; bound it without affecting ranking.
    result['complexity'] = min(5.0, 1+math.log1p(max(0.0, float(row.get('fd_peak') or 1)-1)))
    result['source_spans'] = spans
    return result


def heatmap_segments(row, result):
    coords = np.asarray(wkb.loads(row['geometry']).coords, dtype=float)
    metric = metric_points(coords)
    distances = np.concatenate(([0.0], np.cumsum(np.hypot(*np.diff(metric, axis=0).T))))
    keep = np.concatenate(([True], np.diff(distances) > 1e-9))
    distances, coords = distances[keep], coords[keep]
    segments = []
    for start, end, bucket in result['display_runs']:
        positions = np.concatenate(([start], distances[(distances > start) & (distances < end)], [end]))
        lon = np.interp(positions, distances, coords[:, 0])
        lat = np.interp(positions, distances, coords[:, 1])
        segments.append({'start_m': start, 'end_m': end, 'bucket': bucket,
                         'coordinates': [[float(y), float(x)] for x, y in zip(lon, lat)],
                         'color': cfg.BUCKET_COLORS[bucket-1], 'fd': result['complexity'],
                         'curvature_score': (bucket-1)/4})
    return segments
