#!/usr/bin/env python3
"""Build Serpe's canonical precomputed road Parquet from GeoJSONSeq.

The full-US extract is too large to materialize as one GeoDataFrame. This
builder streams GeoJSONSeq into an on-disk SQLite staging table, then processes
one named-road group at a time and writes Parquet row groups incrementally.
"""

from __future__ import annotations

import argparse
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
from shapely.ops import linemerge, transform, unary_union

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

LOGGER = logging.getLogger("build_precomputed_roads")

DEFAULT_HIGHWAYS = (
    "motorway",
    "trunk",
    "primary",
    "secondary",
    "tertiary",
    "residential",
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
}

OUTPUT_COLUMNS = [
    "road_name",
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


def merged_lines(lines: list[LineString]) -> list[LineString]:
    if not lines:
        return []
    if len(lines) == 1:
        return lines

    unioned = unary_union(lines)
    if isinstance(unioned, LineString):
        return [unioned]

    merged = linemerge(unioned)
    return flatten_lines([merged])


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
        pa.field("road_name", pa.string()),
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
          highway text not null,
          geom_wkb blob not null
        )
        """
    )
    conn.commit()


def insert_batch(conn: sqlite3.Connection, batch: list[tuple[str, str, bytes]]) -> None:
    if not batch:
        return
    conn.executemany(
        "insert into road_segments (road_name, highway, geom_wkb) values (?, ?, ?)",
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
    batch: list[tuple[str, str, bytes]] = []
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
            if highway is None or highway not in highway_filter:
                continue
            road_name = first_nonempty(props.get("name"), props.get("ref"))
            if not road_name:
                continue

            geometry = feature.get("geometry")
            if not geometry:
                continue
            lines = flatten_lines([shape(geometry)])
            for line_geom in lines:
                if len(line_geom.coords) < 2:
                    continue
                projected = transform(to_meters, line_geom)
                if projected.is_empty or projected.length <= 0:
                    continue
                batch.append((road_name, highway, wkb.dumps(projected)))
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
    conn.execute("create index if not exists road_segments_group_idx on road_segments (road_name, highway)")
    conn.commit()
    return read_count, kept_count


def road_groups(conn: sqlite3.Connection) -> Iterator[tuple[str, str]]:
    cursor = conn.execute("select distinct road_name, highway from road_segments order by road_name, highway")
    yield from cursor


def group_lines(conn: sqlite3.Connection, road_name: str, highway: str) -> list[LineString]:
    cursor = conn.execute(
        "select geom_wkb from road_segments where road_name = ? and highway = ?",
        (road_name, highway),
    )
    return flatten_lines([wkb.loads(bytes(row[0])) for row in cursor])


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
        for road_name, highway in road_groups(conn):
            components = merged_lines(group_lines(conn, road_name, highway))
            for component in components:
                row = output_row(road_name, highway, region, component, peak_window_mi)
                if row is None:
                    continue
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
