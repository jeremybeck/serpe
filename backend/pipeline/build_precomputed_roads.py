#!/usr/bin/env python3
"""Build Serpe's canonical precomputed road Parquet from GeoJSONSeq.

The full-US extract is too large to materialize as one GeoDataFrame. This
builder streams GeoJSONSeq into an on-disk SQLite staging table, then processes
one named-road group at a time and writes Parquet row groups incrementally.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import unicodedata
from collections import defaultdict
import json
import logging
import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from typing import Iterable, Iterator

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from pyproj import CRS, Transformer
from shapely import wkb
from shapely.geometry import LineString, MultiLineString, shape
from shapely.ops import transform

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from core.fractal import (  # noqa: E402
    fractal_dim,
    peak_curvature_density,
    resample,
    sliding_fd,
    total_absolute_curvature,
)

from core.surface import SURFACE_COLUMNS, classify_path

LOGGER = logging.getLogger("build_precomputed_roads")

DEFAULT_HIGHWAYS = (
    "motorway",
    "trunk",
    "primary",
    "secondary",
    "tertiary",
    "residential",
    "unclassified",
)

HIGHWAY_SPEEDS_KPH = {
    "motorway": 100.0,
    "motorway_link": 80.0,
    "trunk": 90.0,
    "trunk_link": 70.0,
    "primary": 80.0,
    "primary_link": 60.0,
    "secondary": 60.0,
    "secondary_link": 50.0,
    "tertiary": 50.0,
    "tertiary_link": 40.0,
    "residential": 30.0,
    "unclassified": 50.0,
}

OUTPUT_COLUMNS = [
    *SURFACE_COLUMNS,
    "road_name",
    "stretch_id",
    "path_id",
    "path_index",
    "path_count",
    "way_ids",
    "ref",
    "highway_dominant",
    "lanes_min",
    "lanes_max",
    "maxspeed_mph",
    "center_lon",
    "center_lat",
    "properties",
    "highway",
    "region",
    "length_m",
    "length_mi",
    "avg_speed_kph",
    "fd_overall",
    "fd_peak",
    "curvature_avg",
    "curvature_peak",
    "score",
    "geometry",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build backend/data/precomputed_roads.parquet from GeoJSONSeq."
    )
    parser.add_argument("--input", required=True, help="Input roads.geojsonseq path.")
    parser.add_argument(
        "--output",
        default=str(BACKEND_DIR / "data" / "precomputed_roads.parquet"),
        help="Output Parquet path.",
    )
    parser.add_argument(
        "--highways",
        default=",".join(DEFAULT_HIGHWAYS),
        help="Comma-separated highway classes to keep.",
    )
    parser.add_argument(
        "--peak-window-mi",
        type=float,
        default=1.0,
        help="Window size in miles for peak fractal dimension/curvature.",
    )
    parser.add_argument(
        "--region",
        default=None,
        help="Optional region label to include in the output.",
    )
    parser.add_argument(
        "--work-db",
        default=None,
        help="SQLite staging DB path. Defaults to a temporary file next to output.",
    )
    parser.add_argument(
        "--keep-work-db",
        action="store_true",
        help="Keep the SQLite staging DB after a successful build.",
    )
    parser.add_argument(
        "--row-group-size",
        type=int,
        default=1000,
        help="Output road rows to buffer before flushing a Parquet row group.",
    )
    parser.add_argument(
        "--progress-interval",
        type=int,
        default=100000,
        help="Log progress after this many input features or output roads. Use 0 to disable.",
    )
    return parser.parse_args()


def highway_values(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item) for item in value if item]
    return [part.strip() for part in str(value).split(",") if part.strip()]


def first_nonempty(*values: object) -> str | None:
    for value in values:
        if value is None:
            continue
        try:
            if pd.isna(value):
                continue
        except (TypeError, ValueError):
            pass
        if isinstance(value, list):
            value = ";".join(str(item) for item in value if item)
        value_str = str(value).strip()
        if value_str:
            return value_str
    return None


def flatten_lines(geometries: Iterable[object]) -> list[LineString]:
    lines: list[LineString] = []
    for geom in geometries:
        if geom is None or getattr(geom, "is_empty", True):
            continue
        if isinstance(geom, LineString):
            lines.append(geom)
        elif isinstance(geom, MultiLineString):
            lines.extend([part for part in geom.geoms if not part.is_empty])
    return lines



def road_metrics(geom: LineString, peak_window_mi: float) -> dict[str, float] | None:
    coords = list(geom.coords)
    if len(coords) < 2:
        return None
    pts = resample(coords, spacing_m=10)
    if len(pts) < 2:
        pts = coords
    xs = np.array([point[0] for point in pts], dtype=float)
    ys = np.array([point[1] for point in pts], dtype=float)
    if len(xs) < 2 or np.any(np.isnan(xs)) or np.any(np.isnan(ys)):
        return None

    fd_overall = fractal_dim(xs, ys)
    window_pts = max(2, int((peak_window_mi * 1609.34) / 10))
    fds, _ = sliding_fd(xs, ys, window_pts)
    fd_peak = max(fds) if fds else fd_overall
    curvature_avg = total_absolute_curvature(xs, ys) if len(xs) >= 3 else 0.0
    curvature_peak = peak_curvature_density(xs, ys, window_pts=window_pts) if len(xs) >= 3 else 0.0
    return {
        "fd_overall": float(fd_overall),
        "fd_peak": float(fd_peak),
        "curvature_avg": float(curvature_avg),
        "curvature_peak": float(curvature_peak),
    }


def parquet_schema() -> pa.Schema:
    fields = [
        pa.field("surface_class", pa.string()),
        pa.field("paved_share", pa.float64()),
        pa.field("unpaved_share", pa.float64()),
        pa.field("unknown_share", pa.float64()),
        pa.field("surface_assumed", pa.bool_()),
        pa.field("road_name", pa.string()),
        pa.field("stretch_id", pa.string()),
        pa.field("path_id", pa.string()),
        pa.field("path_index", pa.int32()),
        pa.field("path_count", pa.int32()),
        pa.field("way_ids", pa.list_(pa.int64())),
        pa.field("ref", pa.string()),
        pa.field("highway_dominant", pa.string()),
        pa.field("lanes_min", pa.int32()),
        pa.field("lanes_max", pa.int32()),
        pa.field("maxspeed_mph", pa.float64()),
        pa.field("center_lon", pa.float64()),
        pa.field("center_lat", pa.float64()),
        pa.field("properties", pa.string()),
        pa.field("highway", pa.string()),
        pa.field("region", pa.string()),
        pa.field("length_m", pa.float64()),
        pa.field("length_mi", pa.float64()),
        pa.field("avg_speed_kph", pa.float64()),
        pa.field("fd_overall", pa.float64()),
        pa.field("fd_peak", pa.float64()),
        pa.field("curvature_avg", pa.float64()),
        pa.field("curvature_peak", pa.float64()),
        pa.field("score", pa.float64()),
        pa.field("geometry", pa.binary()),
    ]
    geo_metadata = {
        "version": "1.0.0",
        "primary_column": "geometry",
        "columns": {
            "geometry": {
                "encoding": "WKB",
                "crs": CRS.from_epsg(4326).to_json_dict(),
                "geometry_types": ["LineString"],
            }
        },
    }
    return pa.schema(fields).with_metadata({b"geo": json.dumps(geo_metadata).encode("utf-8")})


def rows_to_table(rows: list[dict[str, object]]) -> pa.Table:
    values = {column: [row.get(column) for row in rows] for column in OUTPUT_COLUMNS}
    return pa.Table.from_pydict(values, schema=parquet_schema())


def setup_staging(conn: sqlite3.Connection) -> None:
    conn.execute("pragma journal_mode = wal")
    conn.execute("pragma synchronous = normal")
    conn.execute("pragma temp_store = file")
    conn.execute(
        """
        create table if not exists road_segments (
          road_name text not null,
          name_key text not null,
          way_id integer not null,
          highway text not null,
          node_ids text not null,
          tags text not null,
          geom_wkb blob not null
        )
        """
    )
    conn.commit()


def insert_batch(conn: sqlite3.Connection, batch: list[tuple]) -> None:
    if not batch:
        return
    conn.executemany(
        "insert into road_segments (road_name, name_key, way_id, highway, node_ids, tags, geom_wkb) values (?, ?, ?, ?, ?, ?, ?)",
        batch,
    )
    conn.commit()
    batch.clear()


def stage_geojsonseq(
    input_path: Path,
    conn: sqlite3.Connection,
    highway_filter: set[str],
    progress_interval: int,
) -> tuple[int, int]:
    to_meters = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform
    batch: list[tuple] = []
    read_count = 0
    kept_count = 0
    started_at = time.monotonic()

    with input_path.open("r", encoding="utf-8") as handle:
        for line_no, raw_line in enumerate(handle, start=1):
            line = raw_line.strip().lstrip("\x1e")
            if not line:
                continue
            read_count += 1
            try:
                feature = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid GeoJSONSeq at line {line_no}: {exc}") from exc

            props = feature.get("properties") or {}
            values = highway_values(props.get("highway"))
            highway = next((value for value in values if value in highway_filter), values[0] if values else None)
            if highway is None or highway not in highway_filter or highway == "track" or props.get("access") == "private":
                continue
            road_name = first_nonempty(props.get("name"), props.get("ref"))
            if not road_name:
                continue

            way_id = osm_way_id(feature)
            node_ids = props.get("@way_nodes")
            if not isinstance(node_ids, list) or len(node_ids) < 2:
                raise ValueError(f"Way {way_id} has no OSM node ids; re-export with --attributes=way_nodes")
            geometry = feature.get("geometry")
            if not geometry:
                continue
            lines = flatten_lines([shape(geometry)])
            if sum(len(part.coords) for part in lines) != len(node_ids):
                raise ValueError(f"Way {way_id} has mismatched OSM node ids and coordinates")
            node_offset = 0
            for line_geom in lines:
                part_nodes = node_ids[node_offset:node_offset + len(line_geom.coords)]
                node_offset += len(line_geom.coords)
                if len(line_geom.coords) < 2:
                    continue
                projected = transform(to_meters, line_geom)
                if projected.is_empty:
                    continue
                batch.append((road_name, normalized_name(road_name), way_id, highway,
                              json.dumps(part_nodes), json.dumps(props, sort_keys=True), wkb.dumps(projected)))
                kept_count += 1
                if len(batch) >= 10000:
                    insert_batch(conn, batch)

            if progress_interval > 0 and read_count % progress_interval == 0:
                LOGGER.info(
                    "Staged %s road segments from %s input features in %.1fs",
                    kept_count,
                    read_count,
                    time.monotonic() - started_at,
                )

    insert_batch(conn, batch)
    conn.execute("create index if not exists road_segments_group_idx on road_segments (name_key)")
    conn.commit()
    return read_count, kept_count


def normalized_name(name: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", name).casefold().split())


def osm_way_id(feature: dict) -> int:
    value = feature.get("id")
    if not isinstance(value, str) or not re.fullmatch(r"w-?\d+", value):
        raise ValueError("Missing OSM way id; re-export with --add-unique-id=type_id")
    return int(value[1:])


def identity(name_key: str, way_ids: Iterable[int]) -> str:
    value = json.dumps([name_key, sorted(set(way_ids))], separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def road_groups(conn: sqlite3.Connection) -> Iterator[str]:
    for row in conn.execute("select distinct name_key from road_segments order by name_key"):
        yield row[0]


def group_segments(conn: sqlite3.Connection, name_key: str) -> list[dict]:
    return [dict(road_name=row[0], way_id=row[1], highway=row[2],
                 nodes=json.loads(row[3]), tags=json.loads(row[4]), geom=wkb.loads(bytes(row[5])))
            for row in conn.execute(
                "select road_name, way_id, highway, node_ids, tags, geom_wkb from road_segments "
                "where name_key = ? order by way_id, geom_wkb", (name_key,))]


def connected_components(segments: list[dict]) -> list[list[dict]]:
    """Use shared OSM nodes, never spatial crossings, to define a stretch."""
    parent = list(range(len(segments)))
    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    owner = {}
    for i, segment in enumerate(segments):
        for node in segment["nodes"]:
            if node in owner:
                parent[root(i)] = root(owner[node])
            owner[node] = i
    groups = defaultdict(list)
    for i, segment in enumerate(segments):
        groups[root(i)].append(segment)
    return list(groups.values())


def parse_lanes(value: object) -> list[int]:
    return [int(part) for part in re.split(r"[;|]", str(value or "")) if part.strip().isdigit() and int(part) > 0]


def speed_mph(value: object) -> float | None:
    if value is None:
        return None
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(mph|km/h|kph)?\s*", str(value), re.I)
    if not match:
        return None
    speed = float(match[1])
    return speed if (match[2] or "").lower() == "mph" else speed / 1.609344


def path_attributes(contributors: list[tuple[dict, float]]) -> dict:
    total = sum(length for _, length in contributors)
    classes = defaultdict(float)
    refs = defaultdict(float)
    lanes = []
    speeds = []
    raw = []
    for segment, length in contributors:
        tags = segment["tags"]
        classes[segment["highway"]] += length
        for ref in str(tags.get("ref") or "").split(";"):
            if ref.strip():
                refs[ref.strip()] += length
        if length > 0:
            lanes.extend(parse_lanes(tags.get("lanes")))
        speed = speed_mph(tags.get("maxspeed"))
        if speed is not None and length > 0:
            speeds.append((speed, length))
        raw.append({"way_id": segment["way_id"], "length_m": length, "length_share": length / total,
                    "tags": {key: value for key, value in tags.items()
                             if key in ("ref", "highway", "lanes", "maxspeed", "surface", "tracktype", "smoothness", "seasonal", "lit", "oneway", "junction")
                             or ":conditional" in key}})
    dominant = min(classes, key=lambda key: (-classes[key], key))
    return {**classify_path(raw), "highway_dominant": dominant,
            "ref": ";".join(sorted(refs, key=lambda key: (-refs[key], key))) or None,
            "lanes_min": min(lanes) if lanes else None, "lanes_max": max(lanes) if lanes else None,
            "maxspeed_mph": sum(speed * length for speed, length in speeds) / sum(length for _, length in speeds) if speeds else None,
            "properties": json.dumps({"way_attributes": raw, "highway_length_shares":
                                      {key: value / total for key, value in sorted(classes.items())}}, sort_keys=True)}


def topology_paths(segments: list[dict]) -> list[tuple[LineString, list[dict]]]:
    """Merge whole ways only through shared endpoint IDs of degree two.

    Geometry is payload, never an adjacency or provenance key. An interior
    junction connects the parent stretch but leaves the through-way intact,
    matching endpoint linemerge semantics without joining coincident nodes.
    Parallel/overlapping ways remain distinct graph edges.
    """
    edges = sorted(segments, key=lambda segment: (segment["way_id"], tuple(segment["nodes"])))
    incident = defaultdict(list)
    for index, segment in enumerate(edges):
        incident[segment["nodes"][0]].append(index)
        incident[segment["nodes"][-1]].append(index)
    visited = set()
    paths = []

    def walk(start_node: int, edge_index: int) -> None:
        coordinates = []
        contributors = []
        node = start_node
        while edge_index not in visited:
            segment = edges[edge_index]
            visited.add(edge_index)
            points = list(segment["geom"].coords)
            if segment["nodes"][0] == node:
                node = segment["nodes"][-1]
            else:
                points.reverse()
                node = segment["nodes"][0]
            if coordinates and coordinates[-1] != points[0]:
                raise ValueError("Inconsistent coordinates for a shared OSM node")
            coordinates.extend(points if not coordinates else points[1:])
            contributors.append(segment)
            if len(incident[node]) != 2:
                break
            remaining = [index for index in incident[node] if index not in visited]
            if not remaining:
                break
            edge_index = remaining[0]
        paths.append((LineString(coordinates), contributors))

    # Open paths start at junctions/dead ends. Remaining edges form cycles.
    for node in sorted(incident):
        if len(incident[node]) != 2:
            for edge_index in incident[node]:
                if edge_index not in visited:
                    walk(node, edge_index)
    for index, segment in enumerate(edges):
        if index not in visited:
            walk(segment["nodes"][0], index)
    return paths


def component_rows(name_key: str, segments: list[dict], region: str | None, peak_window_mi: float) -> list[dict]:
    paths = topology_paths(segments)
    parent_id = identity(name_key, [segment["way_id"] for segment in segments])
    records = []
    for path, source_segments in paths:
        contributors = [(segment, float(segment["geom"].length)) for segment in source_segments]
        way_ids = sorted({segment["way_id"] for segment in source_segments})
        if path.length <= 0:
            LOGGER.warning(
                "Skipping degenerate path %s in stretch %s: zero length, way_ids=%s",
                identity(name_key, way_ids), parent_id, way_ids,
            )
            continue
        attributes = path_attributes(contributors)
        name = min(segment["road_name"] for segment, _ in contributors)
        row = output_row(name, attributes["highway_dominant"], region, path, peak_window_mi)
        if row is None:
            raise ValueError(f"Could not compute metrics for {name}; refusing to drop a path")
        geom = wkb.loads(row["geometry"])
        row.update(attributes, stretch_id=parent_id, path_id=identity(name_key, way_ids), way_ids=way_ids,
                   center_lon=geom.centroid.x, center_lat=geom.centroid.y)
        records.append(row)
    if len({row["path_id"] for row in records}) != len(records):
        raise ValueError(f"Path identity collision in {name_key}: distinct paths have identical contributing way ids")
    records.sort(key=lambda row: (-row["length_m"], min(row["way_ids"]), row["path_id"]))
    for index, row in enumerate(records, 1):
        row.update(path_index=index, path_count=len(records))
    if abs(sum(row["length_m"] for row in records) - sum(segment["geom"].length for segment in segments)) > 1:
        raise ValueError(f"Path length conservation failed for {name_key}")
    return records


def output_row(
    road_name: str,
    highway: str,
    region: str | None,
    geom_m: LineString,
    peak_window_mi: float,
) -> dict[str, object] | None:
    length_m = float(geom_m.length)
    if length_m <= 0:
        return None
    metrics = road_metrics(geom_m, peak_window_mi)
    if metrics is None:
        return None
    to_degrees = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform
    geom_4326 = transform(to_degrees, geom_m)
    return {
        "road_name": road_name,
        "highway": highway,
        "region": region,
        "length_m": length_m,
        "length_mi": length_m / 1609.34,
        "avg_speed_kph": HIGHWAY_SPEEDS_KPH.get(str(highway), 50.0),
        **metrics,
        "score": metrics["fd_peak"],
        "geometry": wkb.dumps(geom_4326),
    }


def write_roads(
    conn: sqlite3.Connection,
    output_path: Path,
    region: str | None,
    peak_window_mi: float,
    row_group_size: int,
    progress_interval: int,
) -> int:
    if row_group_size <= 0:
        raise ValueError("row_group_size must be greater than 0")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    writer = pq.ParquetWriter(output_path, parquet_schema())
    rows: list[dict[str, object]] = []
    written = 0
    started_at = time.monotonic()

    try:
        for name_key in road_groups(conn):
            for component in connected_components(group_segments(conn, name_key)):
                for row in component_rows(name_key, component, region, peak_window_mi):
                    rows.append(row)
                    if len(rows) >= row_group_size:
                        writer.write_table(rows_to_table(rows))
                        written += len(rows)
                        rows.clear()
                        if progress_interval > 0 and written % progress_interval == 0:
                            LOGGER.info("Wrote %s output roads in %.1fs", written, time.monotonic() - started_at)
        if rows:
            writer.write_table(rows_to_table(rows))
            written += len(rows)
    finally:
        writer.close()

    return written


def default_work_db(output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        prefix=f"{output_path.stem}.",
        suffix=".sqlite",
        dir=output_path.parent,
        delete=False,
    )
    handle.close()
    return Path(handle.name)


def cleanup_work_db(work_db: Path) -> None:
    for path in (work_db, Path(f"{work_db}-wal"), Path(f"{work_db}-shm")):
        if path.exists():
            os.unlink(path)


def build_streaming_roads(
    input_path: Path,
    output_path: Path,
    highway_filter: set[str],
    peak_window_mi: float,
    region: str | None,
    work_db: Path,
    row_group_size: int,
    progress_interval: int,
) -> tuple[int, int, int]:
    if work_db.exists():
        cleanup_work_db(work_db)
    conn = sqlite3.connect(work_db)
    try:
        setup_staging(conn)
        read_count, kept_count = stage_geojsonseq(input_path, conn, highway_filter, progress_interval)
        written_count = write_roads(
            conn,
            output_path,
            region,
            peak_window_mi,
            row_group_size,
            progress_interval,
        )
        return read_count, kept_count, written_count
    finally:
        conn.close()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args()
    input_path = Path(args.input)
    output_path = Path(args.output)
    if not input_path.exists():
        LOGGER.error("Input GeoJSONSeq does not exist: %s", input_path)
        return 1

    highways = {value.strip() for value in args.highways.split(",") if value.strip()}
    work_db = Path(args.work_db) if args.work_db else default_work_db(output_path)
    LOGGER.info("Streaming %s through SQLite staging DB %s", input_path, work_db)
    try:
        read_count, kept_count, written_count = build_streaming_roads(
            input_path,
            output_path,
            highways,
            args.peak_window_mi,
            args.region,
            work_db,
            args.row_group_size,
            args.progress_interval,
        )
    finally:
        if not args.keep_work_db:
            cleanup_work_db(work_db)

    LOGGER.info(
        "Read %s features, staged %s segments, wrote %s roads to %s",
        read_count,
        kept_count,
        written_count,
        output_path,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
