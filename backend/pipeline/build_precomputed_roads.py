#!/usr/bin/env python3
"""Build Serpe's canonical precomputed road Parquet from GeoJSONSeq."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Iterable

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import LineString, MultiLineString, shape
from shapely.ops import linemerge, unary_union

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


def read_geojsonseq(path: Path) -> gpd.GeoDataFrame:
    rows = []
    with path.open("r", encoding="utf-8") as handle:
        for line_no, raw_line in enumerate(handle, start=1):
            line = raw_line.strip().lstrip("\x1e")
            if not line:
                continue
            try:
                feature = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid GeoJSONSeq at line {line_no}: {exc}") from exc

            geometry = feature.get("geometry")
            if not geometry:
                continue
            props = feature.get("properties") or {}
            rows.append({**props, "geometry": shape(geometry)})

    if not rows:
        return gpd.GeoDataFrame(columns=["geometry"], geometry="geometry", crs="EPSG:4326")
    return gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:4326")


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


def normalize_to_linestring(geom: object) -> LineString | None:
    if geom is None or getattr(geom, "is_empty", True):
        return None
    if isinstance(geom, LineString):
        return geom
    if isinstance(geom, MultiLineString):
        return max(geom.geoms, key=lambda part: part.length, default=None)
    return None


def merged_line(lines: list[LineString]) -> LineString | None:
    if not lines:
        return None
    if len(lines) == 1:
        return lines[0]
    unioned = unary_union(lines)
    if isinstance(unioned, LineString):
        return unioned
    merged = linemerge(unioned)
    return normalize_to_linestring(merged)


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


def build_roads(
    source: gpd.GeoDataFrame,
    highway_filter: set[str],
    peak_window_mi: float,
    region: str | None,
) -> gpd.GeoDataFrame:
    if source.empty:
        return gpd.GeoDataFrame(columns=["geometry"], geometry="geometry", crs="EPSG:4326")

    roads = source.copy()
    roads["highway_values"] = roads.get("highway", pd.Series(index=roads.index)).apply(highway_values)
    roads = roads[roads["highway_values"].apply(lambda values: bool(set(values) & highway_filter))].copy()
    roads["highway"] = roads["highway_values"].apply(lambda values: next((v for v in values if v in highway_filter), values[0] if values else None))
    roads["road_name"] = roads.apply(lambda row: first_nonempty(row.get("name"), row.get("ref")), axis=1)
    roads = roads[roads["road_name"].notna() & (roads["road_name"] != "")].copy()
    if roads.empty:
        return gpd.GeoDataFrame(columns=["geometry"], geometry="geometry", crs="EPSG:4326")

    projected = roads.to_crs("EPSG:3857")
    rows = []
    for (road_name, highway), group in projected.groupby(["road_name", "highway"], dropna=False):
        lines = flatten_lines(group.geometry)
        geom_m = merged_line(lines)
        if geom_m is None:
            continue
        length_m = float(sum(line.length for line in lines))
        if length_m <= 0:
            continue
        metrics = road_metrics(geom_m, peak_window_mi)
        if metrics is None:
            continue
        avg_speed_kph = HIGHWAY_SPEEDS_KPH.get(str(highway), 50.0)
        rows.append(
            {
                "road_name": str(road_name),
                "highway": None if pd.isna(highway) else str(highway),
                "region": region,
                "length_m": length_m,
                "length_mi": length_m / 1609.34,
                "avg_speed_kph": avg_speed_kph,
                **metrics,
                "score": metrics["fd_peak"],
                "geometry": geom_m,
            }
        )

    output = gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:3857")
    if output.empty:
        return output.to_crs("EPSG:4326")
    return output.to_crs("EPSG:4326")


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args()
    input_path = Path(args.input)
    output_path = Path(args.output)
    if not input_path.exists():
        LOGGER.error("Input GeoJSONSeq does not exist: %s", input_path)
        return 1

    highways = {value.strip() for value in args.highways.split(",") if value.strip()}
    LOGGER.info("Reading %s", input_path)
    source = read_geojsonseq(input_path)
    LOGGER.info("Read %s features", len(source))
    roads = build_roads(source, highways, args.peak_window_mi, args.region)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    roads.to_parquet(output_path, index=False)
    LOGGER.info("Wrote %s roads to %s", len(roads), output_path)
    if not roads.empty:
        LOGGER.info(
            "Metrics: length_mi %.2f-%.2f, fd_peak %.4f-%.4f",
            roads["length_mi"].min(),
            roads["length_mi"].max(),
            roads["fd_peak"].min(),
            roads["fd_peak"].max(),
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
