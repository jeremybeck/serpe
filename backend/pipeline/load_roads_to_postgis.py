#!/usr/bin/env python3
"""Load Serpe precomputed road Parquet into PostGIS."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd
import pyarrow.parquet as pq
from pyproj import CRS
from shapely import wkb as shapely_wkb
from shapely.geometry import LineString, MultiLineString
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

LOGGER = logging.getLogger("load_roads_to_postgis")
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
from core.surface import classify_path
from core.score_config import FLOAT_COLUMNS, INT_COLUMNS, SCORE_COLUMNS
from core.section_config import SECTION_FIELDS
from pipeline.dataset_census import prepare as prepare_census, refresh as refresh_census
DEFAULT_INPUT = BACKEND_DIR / "data" / "precomputed_roads.parquet"
PIPELINE_VERSION = "postgis-atomic-sections-v6"


class LoadPostGISError(RuntimeError):
    def __init__(self, message: str, loaded_count: int):
        super().__init__(message)
        self.loaded_count = loaded_count


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Load processed Serpe roads into PostGIS.")
    parser.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL"),
        help="Postgres/PostGIS URL. Defaults to DATABASE_URL.",
    )
    parser.add_argument(
        "--input",
        default=str(DEFAULT_INPUT),
        help="Input precomputed road Parquet path.",
    )
    parser.add_argument("--region", default=None, help="Region label for loaded roads.")
    parser.add_argument("--source-name", default="precomputed_roads.parquet")
    parser.add_argument("--source-pbf-path", default=None)
    parser.add_argument(
        "--highways",
        default="motorway,trunk,primary,secondary,tertiary,residential,unclassified",
        help="Comma-separated highway classes used by the source data.",
    )
    parser.add_argument(
        "--simplify-tolerance",
        type=float,
        default=0.0005,
        help="Simplification tolerance in EPSG:4326 degrees for geom_simplified.",
    )
    parser.add_argument(
        "--skip-road-details",
        action="store_true",
        help="Do not populate road_details.full_geom/metrics.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=1000,
        help="Rows to normalize and upsert per committed batch.",
    )
    parser.add_argument(
        "--progress-interval",
        type=int,
        default=5000,
        help="Log progress after this many loaded rows.",
    )
    parser.add_argument(
        "--skip-road-search-refresh",
        action="store_true",
        help="Do not refresh the road_search serving table after loading.",
    )
    parser.add_argument(
        "--refresh-road-search-only",
        action="store_true",
        help="Refresh road_search from existing roads and exit without loading Parquet.",
    )
    parser.add_argument("--coverage", type=Path, help="Optional coverage.geojson from the same section build.")
    parser.add_argument("--replace", action="store_true", help="Stage and atomically replace the entire serving dataset (not one region).")
    parser.add_argument('--delete-first',action='store_true',help='Backup-gated TRUNCATE/COPY; downtime accepted explicitly by owner.')
    parser.add_argument('--backup-manifest',type=Path)
    parser.add_argument('--owner-approval-ref')
    parser.add_argument('--pg-restore',default='pg_restore')
    parser.add_argument('--migrations-after-truncate',type=Path,nargs='+',default=[],
        help='Delete-first only: schema files (010, 011) applied on the emptied tables right after TRUNCATE.')
    parser.add_argument("--resume-run", help="Resume an interrupted replacement run with the identical input and options.")
    parser.add_argument("--stage-only", action="store_true", help="Validate replacement staging without publishing it.")
    parser.add_argument("--notes", default=None)
    return parser.parse_args()


def engine_url(database_url: str) -> str:
    if database_url.startswith("postgresql://"):
        return database_url.replace("postgresql://", "postgresql+psycopg://", 1)
    if database_url.startswith("postgres://"):
        return database_url.replace("postgres://", "postgresql+psycopg://", 1)
    return database_url


def make_engine(database_url: str) -> Engine:
    return create_engine(engine_url(database_url), future=True)


def normalize_linestring(geom: object) -> LineString | None:
    if geom is None or getattr(geom, "is_empty", True):
        return None
    if isinstance(geom, LineString):
        return geom
    if isinstance(geom, MultiLineString):
        raise ValueError("Multipart geometry is not a path; rebuild as separate LineString rows")
    return None


def clean_value(value: Any) -> Any:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(value, "item"):
        return value.item()
    return value



def geometry_wkt(geom: object) -> str | None:
    if geom is None or getattr(geom, "is_empty", True):
        return None
    return geom.wkt


def load_roads(path: Path) -> gpd.GeoDataFrame:
    roads = gpd.read_parquet(path)
    if roads.crs is None:
        roads = roads.set_crs("EPSG:4326")
    elif roads.crs.to_epsg() != 4326:
        roads = roads.to_crs("EPSG:4326")
    return roads


def parquet_crs(parquet_file: pq.ParquetFile) -> CRS | str:
    metadata = parquet_file.metadata.metadata or {}
    raw_geo = metadata.get(b"geo")
    if not raw_geo:
        return "EPSG:4326"
    try:
        geo = json.loads(raw_geo.decode("utf-8"))
        primary_column = geo.get("primary_column", "geometry")
        crs = (geo.get("columns") or {}).get(primary_column, {}).get("crs")
        if crs:
            return CRS.from_user_input(crs)
    except Exception:
        LOGGER.warning("Could not parse GeoParquet CRS metadata; assuming EPSG:4326", exc_info=True)
    return "EPSG:4326"


def geometry_from_parquet_value(value: object) -> object:
    if value is None:
        return None
    if isinstance(value, memoryview):
        value = value.tobytes()
    if isinstance(value, (bytes, bytearray)):
        return shapely_wkb.loads(bytes(value))
    return value


def iter_road_batches(path: Path, batch_size: int) -> Any:
    if batch_size <= 0:
        raise ValueError("batch_size must be greater than 0")

    parquet_file = pq.ParquetFile(path)
    crs = parquet_crs(parquet_file)
    for record_batch in parquet_file.iter_batches(batch_size=batch_size):
        frame = record_batch.to_pandas()
        if "geometry" in frame.columns:
            frame["geometry"] = frame["geometry"].map(geometry_from_parquet_value)
        roads = gpd.GeoDataFrame(frame, geometry="geometry", crs=crs)
        if roads.crs is None:
            roads = roads.set_crs("EPSG:4326")
        elif roads.crs.to_epsg() != 4326:
            roads = roads.to_crs("EPSG:4326")
        yield roads


def create_pipeline_run(
    engine: Engine,
    source_name: str,
    input_path: Path,
    source_pbf_path: str | None,
    region: str | None,
    highway_classes: list[str],
    notes: str | None,
) -> str:
    source_pbf_bytes = None
    if source_pbf_path and Path(source_pbf_path).exists():
        source_pbf_bytes = Path(source_pbf_path).stat().st_size

    with engine.begin() as conn:
        run_id = conn.execute(
            text(
                """
                insert into pipeline_runs (
                  source_name,
                  source_pbf_path,
                  source_pbf_bytes,
                  region,
                  highway_classes,
                  pipeline_version,
                  notes
                )
                values (
                  :source_name,
                  :source_pbf_path,
                  :source_pbf_bytes,
                  :region,
                  :highway_classes,
                  :pipeline_version,
                  :notes
                )
                returning id
                """
            ),
            {
                "source_name": source_name,
                "source_pbf_path": source_pbf_path or str(input_path),
                "source_pbf_bytes": source_pbf_bytes,
                "region": region,
                "highway_classes": highway_classes,
                "pipeline_version": PIPELINE_VERSION,
                "notes": notes,
            },
        ).scalar_one()
    return str(run_id)


def finish_pipeline_run(engine: Engine, run_id: str, status: str, road_count: int, notes: str | None = None) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                update pipeline_runs
                set finished_at = now(),
                    status = :status,
                    road_count = :road_count,
                    notes = coalesce(:notes, notes)
                where id = :run_id
                """
            ),
            {"run_id": run_id, "status": status, "road_count": road_count, "notes": notes},
        )


def section_values(row):
    values = {}
    for key in SECTION_FIELDS:
        value = row.get(key)
        if key in ('counties','states'):
            values[key] = list(value) if isinstance(value,(list,tuple)) or getattr(value,'ndim',0)>0 else None
        else:
            values[key] = clean_value(value)
    return values


def road_params(row: pd.Series, run_id: str, region: str | None, simplify_tolerance: float) -> dict[str, Any] | None:
    pipeline_id = next((clean_value(row.get(key)) for key in ("section_id", "path_id", "stretch_id", "stable_id")
                        if clean_value(row.get(key))), None)
    if not pipeline_id:
        raise ValueError("Missing pipeline identity; rebuild roads with the identity-aware pipeline")
    if (clean_value(row.get("path_count")) or 1) > 1 and not any(
        clean_value(row.get(key)) for key in ("section_id", "path_id", "stable_id")
    ):
        raise ValueError("A multi-path stretch requires a distinct pipeline path id for each row")
    if isinstance(row.geometry, MultiLineString):
        raise ValueError(f"Pipeline row {pipeline_id} is MultiLineString; emit one LineString per path")
    geom = normalize_linestring(row.geometry)
    if geom is None:
        return None
    road_name = clean_value(row.get("road_name"))
    if not road_name:
        return None
    highway = clean_value(row.get("highway"))
    row_region = region or clean_value(row.get("region"))
    score = clean_value(row.get("score"))
    fd_peak = clean_value(row.get("fd_peak"))
    if score is None:
        score = fd_peak

    simplified = geom.simplify(simplify_tolerance, preserve_topology=True)
    simplified = normalize_linestring(simplified) or geom
    bbox = geom.envelope
    center = geom.centroid
    metrics = {
        "fd_overall": clean_value(row.get("fd_overall")),
        "fd_peak": fd_peak,
        "curvature_avg": clean_value(row.get("curvature_avg")),
        "curvature_peak": clean_value(row.get("curvature_peak")),
        "score": score,
    }
    score_values = {key: clean_value(row.get(key)) for key in SCORE_COLUMNS}
    if score_values["peak_density"] is not None:
        metrics.update(score_values, turn_score_version="turn-radius-v1")
        metrics["display_runs"] = json.loads(row.get("display_runs") or "[]")
    raw_properties = clean_value(row.get("properties"))
    properties = json.loads(raw_properties) if isinstance(raw_properties, str) else dict(raw_properties or {})
    properties["source_columns"] = sorted(str(col) for col in row.index if col != "geometry")
    way_ids = row.get("way_ids")
    way_ids = [] if way_ids is None else sorted({int(value) for value in way_ids})
    ways = properties.get("way_attributes") or []
    # Older fixtures can carry arbitrary raw properties rather than P1 records.
    # Missing source evidence stays unknown instead of becoming presumed paved.
    if not isinstance(ways, list) or any(not isinstance(w, dict) or not isinstance(w.get("tags"), dict)
                                          or not isinstance(w.get("length_m"), (int, float)) for w in ways):
        ways = []
    surface_values = classify_path(ways)
    return {
        **surface_values,
        **score_values,
        **section_values(row),
        "heatmap_segments": clean_value(row.get("heatmap_segments")),
        "stable_id": str(pipeline_id),
        "stretch_id": clean_value(row.get("stretch_id")) or str(pipeline_id),
        "path_index": clean_value(row.get("path_index")) or 1,
        "path_count": clean_value(row.get("path_count")) or 1,
        "ref": clean_value(row.get("ref")),
        "highway_dominant": clean_value(row.get("highway_dominant")) or highway,
        "way_ids": way_ids,
        "lanes_min": clean_value(row.get("lanes_min")),
        "lanes_max": clean_value(row.get("lanes_max")),
        "maxspeed_mph": clean_value(row.get("maxspeed_mph")),
        "pipeline_run_id": run_id,
        "road_name": str(road_name),
        "highway": str(highway) if highway else None,
        "region": row_region,
        "length_m": clean_value(row.get("length_m")),
        "length_mi": clean_value(row.get("length_mi")),
        "avg_speed_kph": clean_value(row.get("avg_speed_kph")),
        "fd_overall": metrics["fd_overall"],
        "fd_peak": metrics["fd_peak"],
        "curvature_avg": metrics["curvature_avg"],
        "curvature_peak": metrics["curvature_peak"],
        "score": score,
        "center_wkt": geometry_wkt(center),
        "bbox_wkt": geometry_wkt(bbox),
        "geom_wkt": geometry_wkt(geom),
        "geom_simplified_wkt": geometry_wkt(simplified),
        "properties": json.dumps(properties),
        "metrics": json.dumps(metrics),
    }


CREATE_STAGING_SQL = text(
    """
    create temporary table if not exists road_load_staging (
      stable_id text not null,
      stretch_id text,
      path_index integer,
      path_count integer,
      ref text,
      highway_dominant text,
      way_ids bigint[],
      lanes_min integer,
      lanes_max integer,
      maxspeed_mph double precision,
      surface_class text,
      paved_share double precision,
      unpaved_share double precision,
      unknown_share double precision,
      surface_assumed boolean,
      peak_density double precision,
      overall_density double precision,
      score_0_100 double precision,
      best_stretch_start_m double precision,
      best_stretch_end_m double precision,
      complexity double precision,
      scored_length_m double precision,
      curvy_length_m double precision,
      label_step integer,
      hairpin_count integer,
      hairpin_window_count integer,
      section_id text,
      path_id text,
      parent_stretch_id text,
      section_index integer,
      section_count integer,
      prev_section_id text,
      next_section_id text,
      title text,
      subtitle text,
      counties text[],
      states text[],

      pipeline_run_id uuid not null,
      road_name text not null,
      highway text,
      region text,
      length_m double precision,
      length_mi double precision,
      avg_speed_kph double precision,
      fd_overall double precision,
      fd_peak double precision,
      curvature_avg double precision,
      curvature_peak double precision,
      score double precision,
      center_wkt text not null,
      bbox_wkt text not null,
      geom_wkt text not null,
      geom_simplified_wkt text not null,
      properties text not null,
      heatmap_segments text,
      metrics text not null
    ) on commit delete rows
    """
)


INSERT_STAGING_SQL = text(
    """
    insert into road_load_staging (
      stable_id,
      stretch_id,
      path_index,
      path_count,
      ref,
      highway_dominant,
      way_ids,
      lanes_min,
      lanes_max,
      maxspeed_mph,
      surface_class,
      paved_share,
      unpaved_share,
      unknown_share,
      surface_assumed,
      peak_density,
      overall_density,
      score_0_100,
      best_stretch_start_m,
      best_stretch_end_m,
      complexity,
      scored_length_m,
      curvy_length_m,
      label_step,
      hairpin_count,
      hairpin_window_count,
      section_id,
      path_id,
      parent_stretch_id,
      section_index,
      section_count,
      prev_section_id,
      next_section_id,
      title,
      subtitle,
      counties,
      states,
      pipeline_run_id,
      road_name,
      highway,
      region,
      length_m,
      length_mi,
      avg_speed_kph,
      fd_overall,
      fd_peak,
      curvature_avg,
      curvature_peak,
      score,
      center_wkt,
      bbox_wkt,
      geom_wkt,
      geom_simplified_wkt,
      properties,
      heatmap_segments,
      metrics
    )
    values (
      :stable_id,
      :stretch_id,
      :path_index,
      :path_count,
      :ref,
      :highway_dominant,
      :way_ids,
      :lanes_min,
      :lanes_max,
      :maxspeed_mph,
      :surface_class,
      :paved_share,
      :unpaved_share,
      :unknown_share,
      :surface_assumed,
      :peak_density,
      :overall_density,
      :score_0_100,
      :best_stretch_start_m,
      :best_stretch_end_m,
      :complexity,
      :scored_length_m,
      :curvy_length_m,
      :label_step,
      :hairpin_count,
      :hairpin_window_count,
      :section_id,
      :path_id,
      :parent_stretch_id,
      :section_index,
      :section_count,
      :prev_section_id,
      :next_section_id,
      :title,
      :subtitle,
      :counties,
      :states,
      :pipeline_run_id,
      :road_name,
      :highway,
      :region,
      :length_m,
      :length_mi,
      :avg_speed_kph,
      :fd_overall,
      :fd_peak,
      :curvature_avg,
      :curvature_peak,
      :score,
      :center_wkt,
      :bbox_wkt,
      :geom_wkt,
      :geom_simplified_wkt,
      :properties,
      :heatmap_segments,
      :metrics
    )
    """
)


UPSERT_ROADS_FROM_STAGING_SQL = text(
    """
    insert into roads (
      stable_id,
      stretch_id,
      path_index,
      path_count,
      ref,
      highway_dominant,
      way_ids,
      lanes_min,
      lanes_max,
      maxspeed_mph,
      surface_class,
      paved_share,
      unpaved_share,
      unknown_share,
      surface_assumed,
      peak_density,
      overall_density,
      score_0_100,
      best_stretch_start_m,
      best_stretch_end_m,
      complexity,
      scored_length_m,
      curvy_length_m,
      label_step,
      hairpin_count,
      hairpin_window_count,
      section_id,
      path_id,
      parent_stretch_id,
      section_index,
      section_count,
      prev_section_id,
      next_section_id,
      title,
      subtitle,
      counties,
      states,
      pipeline_run_id,
      road_name,
      highway,
      region,
      length_m,
      length_mi,
      avg_speed_kph,
      fd_overall,
      fd_peak,
      curvature_avg,
      curvature_peak,
      score,
      center,
      bbox,
      geom,
      geom_simplified,
      properties
    )
    select
      stable_id,
      stretch_id,
      path_index,
      path_count,
      ref,
      highway_dominant,
      way_ids,
      lanes_min,
      lanes_max,
      maxspeed_mph,
      surface_class,
      paved_share,
      unpaved_share,
      unknown_share,
      surface_assumed,
      peak_density,
      overall_density,
      score_0_100,
      best_stretch_start_m,
      best_stretch_end_m,
      complexity,
      scored_length_m,
      curvy_length_m,
      label_step,
      hairpin_count,
      hairpin_window_count,
      section_id,
      path_id,
      parent_stretch_id,
      section_index,
      section_count,
      prev_section_id,
      next_section_id,
      title,
      subtitle,
      counties,
      states,
      pipeline_run_id,
      road_name,
      highway,
      region,
      length_m,
      length_mi,
      avg_speed_kph,
      fd_overall,
      fd_peak,
      curvature_avg,
      curvature_peak,
      score,
      ST_SetSRID(ST_GeomFromText(center_wkt), 4326),
      ST_SetSRID(ST_GeomFromText(bbox_wkt), 4326),
      ST_SetSRID(ST_GeomFromText(geom_wkt), 4326),
      ST_SetSRID(ST_GeomFromText(geom_simplified_wkt), 4326),
      cast(properties as jsonb)
    from road_load_staging
    on conflict (stable_id) do update set
      stretch_id = excluded.stretch_id,
      path_index = excluded.path_index,
      path_count = excluded.path_count,
      ref = excluded.ref,
      highway_dominant = excluded.highway_dominant,
      way_ids = excluded.way_ids,
      lanes_min = excluded.lanes_min,
      lanes_max = excluded.lanes_max,
      maxspeed_mph = excluded.maxspeed_mph,
      surface_class = excluded.surface_class,
      paved_share = excluded.paved_share,
      unpaved_share = excluded.unpaved_share,
      unknown_share = excluded.unknown_share,
      surface_assumed = excluded.surface_assumed,
      peak_density = excluded.peak_density,
      overall_density = excluded.overall_density,
      score_0_100 = excluded.score_0_100,
      best_stretch_start_m = excluded.best_stretch_start_m,
      best_stretch_end_m = excluded.best_stretch_end_m,
      complexity = excluded.complexity,
      scored_length_m = excluded.scored_length_m,
      curvy_length_m = excluded.curvy_length_m,
      label_step = excluded.label_step,
      hairpin_count = excluded.hairpin_count,
      hairpin_window_count = excluded.hairpin_window_count,
      section_id = excluded.section_id,
      path_id = excluded.path_id,
      parent_stretch_id = excluded.parent_stretch_id,
      section_index = excluded.section_index,
      section_count = excluded.section_count,
      prev_section_id = excluded.prev_section_id,
      next_section_id = excluded.next_section_id,
      title = excluded.title,
      subtitle = excluded.subtitle,
      counties = excluded.counties,
      states = excluded.states,
      pipeline_run_id = excluded.pipeline_run_id,
      road_name = excluded.road_name,
      highway = excluded.highway,
      region = excluded.region,
      length_m = excluded.length_m,
      length_mi = excluded.length_mi,
      avg_speed_kph = excluded.avg_speed_kph,
      fd_overall = excluded.fd_overall,
      fd_peak = excluded.fd_peak,
      curvature_avg = excluded.curvature_avg,
      curvature_peak = excluded.curvature_peak,
      score = excluded.score,
      center = excluded.center,
      bbox = excluded.bbox,
      geom = excluded.geom,
      geom_simplified = excluded.geom_simplified,
      properties = excluded.properties,
      updated_at = now()
    """
)


UPSERT_DETAILS_FROM_STAGING_SQL = text(
    """
    insert into road_details (road_id, full_geom, metrics, heatmap_segments)
    select
      roads.id,
      ST_SetSRID(ST_GeomFromText(road_load_staging.geom_wkt), 4326),
      cast(road_load_staging.metrics as jsonb),
      cast(road_load_staging.heatmap_segments as jsonb)
    from road_load_staging
    join roads on roads.stable_id = road_load_staging.stable_id
    on conflict (road_id) do update set
      full_geom = excluded.full_geom,
      metrics = excluded.metrics,
      heatmap_segments = excluded.heatmap_segments,
      updated_at = now()
    """
)


CREATE_ROAD_SEARCH_SQL = text(
    """
    create table if not exists road_search (
      road_id uuid primary key references roads(id) on delete cascade,
      road_name text not null,
      highway text,
      stretch_id text,
      path_index integer,
      path_count integer,
      ref text,
      highway_dominant text,
      way_ids bigint[],
      lanes_min integer,
      lanes_max integer,
      maxspeed_mph double precision,
      surface_class text,
      paved_share double precision,
      unpaved_share double precision,
      unknown_share double precision,
      surface_assumed boolean,
      peak_density double precision,
      overall_density double precision,
      score_0_100 double precision,
      best_stretch_start_m double precision,
      best_stretch_end_m double precision,
      complexity double precision,
      scored_length_m double precision,
      curvy_length_m double precision,
      label_step integer,
      hairpin_count integer,
      hairpin_window_count integer,
      section_id text,
      path_id text,
      parent_stretch_id text,
      section_index integer,
      section_count integer,
      prev_section_id text,
      next_section_id text,
      title text,
      subtitle text,
      counties text[],
      states text[],
      region text,
      length_mi double precision,
      avg_speed_kph double precision,
      fd_overall double precision,
      fd_peak double precision,
      curvature_avg double precision,
      curvature_peak double precision,
      score double precision,
      bbox geometry(Polygon, 4326) not null,
      center geometry(Point, 4326) not null,
      updated_at timestamptz not null default now()
    )
    """
)


REFRESH_ROAD_SEARCH_SQL = text(
    """
    insert into road_search (
      road_id,
      road_name,
      stretch_id,
      path_index,
      path_count,
      ref,
      highway_dominant,
      way_ids,
      lanes_min,
      lanes_max,
      maxspeed_mph,
      surface_class,
      paved_share,
      unpaved_share,
      unknown_share,
      surface_assumed,
      peak_density,
      overall_density,
      score_0_100,
      best_stretch_start_m,
      best_stretch_end_m,
      complexity,
      scored_length_m,
      curvy_length_m,
      label_step,
      hairpin_count,
      hairpin_window_count,
      section_id,
      path_id,
      parent_stretch_id,
      section_index,
      section_count,
      prev_section_id,
      next_section_id,
      title,
      subtitle,
      counties,
      states,
      highway,
      region,
      length_mi,
      avg_speed_kph,
      fd_overall,
      fd_peak,
      curvature_avg,
      curvature_peak,
      score,
      bbox,
      center,
      updated_at
    )
    select
      id,
      road_name,
      stretch_id,
      path_index,
      path_count,
      ref,
      highway_dominant,
      way_ids,
      lanes_min,
      lanes_max,
      maxspeed_mph,
      surface_class,
      paved_share,
      unpaved_share,
      unknown_share,
      surface_assumed,
      peak_density,
      overall_density,
      score_0_100,
      best_stretch_start_m,
      best_stretch_end_m,
      complexity,
      scored_length_m,
      curvy_length_m,
      label_step,
      hairpin_count,
      hairpin_window_count,
      section_id,
      path_id,
      parent_stretch_id,
      section_index,
      section_count,
      prev_section_id,
      next_section_id,
      title,
      subtitle,
      counties,
      states,
      highway,
      region,
      length_mi,
      avg_speed_kph,
      fd_overall,
      fd_peak,
      curvature_avg,
      curvature_peak,
      score,
      bbox,
      center,
      now()
    from roads
    where bbox is not null
      and center is not null
    on conflict (road_id) do update set
      road_name = excluded.road_name,
      stretch_id = excluded.stretch_id,
      path_index = excluded.path_index,
      path_count = excluded.path_count,
      ref = excluded.ref,
      highway_dominant = excluded.highway_dominant,
      way_ids = excluded.way_ids,
      lanes_min = excluded.lanes_min,
      lanes_max = excluded.lanes_max,
      maxspeed_mph = excluded.maxspeed_mph,
      surface_class = excluded.surface_class,
      paved_share = excluded.paved_share,
      unpaved_share = excluded.unpaved_share,
      unknown_share = excluded.unknown_share,
      surface_assumed = excluded.surface_assumed,
      peak_density = excluded.peak_density,
      overall_density = excluded.overall_density,
      score_0_100 = excluded.score_0_100,
      best_stretch_start_m = excluded.best_stretch_start_m,
      best_stretch_end_m = excluded.best_stretch_end_m,
      complexity = excluded.complexity,
      scored_length_m = excluded.scored_length_m,
      curvy_length_m = excluded.curvy_length_m,
      label_step = excluded.label_step,
      hairpin_count = excluded.hairpin_count,
      hairpin_window_count = excluded.hairpin_window_count,
      section_id = excluded.section_id,
      path_id = excluded.path_id,
      parent_stretch_id = excluded.parent_stretch_id,
      section_index = excluded.section_index,
      section_count = excluded.section_count,
      prev_section_id = excluded.prev_section_id,
      next_section_id = excluded.next_section_id,
      title = excluded.title,
      subtitle = excluded.subtitle,
      counties = excluded.counties,
      states = excluded.states,
      highway = excluded.highway,
      region = excluded.region,
      length_mi = excluded.length_mi,
      avg_speed_kph = excluded.avg_speed_kph,
      fd_overall = excluded.fd_overall,
      fd_peak = excluded.fd_peak,
      curvature_avg = excluded.curvature_avg,
      curvature_peak = excluded.curvature_peak,
      score = excluded.score,
      bbox = excluded.bbox,
      center = excluded.center,
      updated_at = excluded.updated_at
    """
)


DELETE_STALE_ROAD_SEARCH_SQL = text(
    """
    delete from road_search search
    where not exists (
      select 1
      from roads
      where roads.id = search.road_id
    )
    """
)


CREATE_ROAD_SEARCH_INDEX_SQL = [
    text("create index if not exists road_search_bbox_gix on road_search using gist (bbox)"),
    text("create index if not exists road_search_center_gix on road_search using gist (center)"),
    text(
        """
        create index if not exists road_search_rank_idx on road_search (
          curvature_peak desc nulls last,
          curvature_avg desc nulls last,
          score desc nulls last,
          fd_peak desc nulls last,
          fd_overall desc nulls last
        )
        """
    ),
    text("create index if not exists road_search_filters_idx on road_search (length_mi, avg_speed_kph)"),
    text("create index if not exists road_search_name_idx on road_search (road_name)"),
    text(
        """
        create index if not exists road_search_interesting_bbox_gix on road_search using gist (bbox)
        where curvature_peak >= 0.003
           or fd_peak >= 1.08
           or fd_overall >= 1.08
        """
    ),
]


def search_is_view(conn):
    result = conn.execute(text("select relkind from pg_class where oid=to_regclass('road_search')"))
    return result is not None and result.scalar_one_or_none() == 'v'


def refresh_search_rows(conn):
    if not search_is_view(conn):
        conn.execute(REFRESH_ROAD_SEARCH_SQL)
        conn.execute(DELETE_STALE_ROAD_SEARCH_SQL)


def refresh_road_search(engine: Engine) -> None:
    """Refresh the narrow discovery table used by production PostGIS queries."""
    started_at = time.monotonic()
    with engine.begin() as conn:
        prepare_census(conn)
        if search_is_view(conn):
            conn.execute(text('analyze roads'))
            refresh_census(conn)
            return
        conn.execute(CREATE_ROAD_SEARCH_SQL)
        conn.execute(REFRESH_ROAD_SEARCH_SQL)
        conn.execute(DELETE_STALE_ROAD_SEARCH_SQL)
        for statement in CREATE_ROAD_SEARCH_INDEX_SQL:
            conn.execute(statement)
        conn.execute(text("analyze road_search"))
        refresh_census(conn)
    LOGGER.info("Refreshed road_search in %.2fs", time.monotonic() - started_at)


def load_to_postgis(
    engine: Engine,
    roads: Any,
    run_id: str,
    region: str | None,
    simplify_tolerance: float,
    skip_road_details: bool,
    batch_size: int = 1000,
    progress_interval: int = 5000,
    refresh_search: bool = True,
) -> int:
    if batch_size <= 0:
        raise ValueError("batch_size must be greater than 0")
    with engine.begin() as conn:
        prepare_census(conn)

    loaded = 0
    skipped = 0
    total_rows = len(roads) if hasattr(roads, "__len__") else None
    next_progress = progress_interval if progress_interval > 0 else None
    LOGGER.info(
        "Loading %s candidate rows in batches of %s%s",
        total_rows if total_rows is not None else "streamed",
        batch_size,
        " without road_details" if skip_road_details else "",
    )

    try:
        with engine.connect() as conn:
            conn.execute(CREATE_STAGING_SQL)
            conn.commit()
            batch: list[dict[str, Any]] = []
            road_frames = roads if not hasattr(roads, "iterrows") else [roads]
            for road_frame in road_frames:
                for _, row in road_frame.iterrows():
                    params = road_params(row, run_id, region, simplify_tolerance)
                    if params is None:
                        skipped += 1
                        continue
                    batch.append(params)
                    if len(batch) >= batch_size:
                        started_at = time.monotonic()
                        with conn.begin():
                            conn.execute(INSERT_STAGING_SQL, batch)
                            conn.execute(UPSERT_ROADS_FROM_STAGING_SQL)
                            if not skip_road_details:
                                conn.execute(UPSERT_DETAILS_FROM_STAGING_SQL)
                        loaded += len(batch)
                        LOGGER.info("Committed batch of %s rows in %.2fs", len(batch), time.monotonic() - started_at)
                        batch = []
                        if next_progress is not None and loaded >= next_progress:
                            LOGGER.info("Progress: loaded=%s skipped=%s total=%s", loaded, skipped, total_rows)
                            while next_progress <= loaded:
                                next_progress += progress_interval

            if batch:
                started_at = time.monotonic()
                with conn.begin():
                    conn.execute(INSERT_STAGING_SQL, batch)
                    conn.execute(UPSERT_ROADS_FROM_STAGING_SQL)
                    if not skip_road_details:
                        conn.execute(UPSERT_DETAILS_FROM_STAGING_SQL)
                loaded += len(batch)
                LOGGER.info("Committed final batch of %s rows in %.2fs", len(batch), time.monotonic() - started_at)
    except Exception as exc:
        raise LoadPostGISError(f"Load failed after {loaded} committed rows", loaded) from exc

    with engine.begin() as conn:
        conn.execute(text("analyze roads"))
        if not skip_road_details:
            conn.execute(text("analyze road_details"))
    if refresh_search:
        refresh_road_search(engine)
    else:
        with engine.begin() as conn:
            refresh_census(conn)
    LOGGER.info("Finished loading: loaded=%s skipped=%s total=%s", loaded, skipped, total_rows)
    return loaded


def load_coverage(engine, path, run_id):
    feature = json.loads(Path(path).read_text())
    geometry = feature['geometry']
    properties = feature.get('properties') or {}
    with engine.begin() as conn:
        prepare_census(conn)
        conn.execute(text("""
          insert into coverage_areas(name,geom,properties,pipeline_run_id)
          values (:name,ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(:geometry),4326)),cast(:properties as jsonb),cast(:run_id as uuid))
          on conflict(name) do update set geom=excluded.geom,properties=excluded.properties,
            pipeline_run_id=excluded.pipeline_run_id,updated_at=now()
        """), dict(name=properties.get('name') or 'coverage',geometry=json.dumps(geometry),
                    properties=json.dumps(properties),run_id=run_id))
        refresh_census(conn)


def vacuum_browse(engine: Engine) -> None:
    """After a committed publication, make road_browse index-only scannable.
    A failure here leaves a correct (slower until autovacuum) table."""
    from pipeline import browse_serving
    try:
        browse_serving.vacuum(engine)
    except Exception as exc:  # pragma: no cover - logged, never fails the load
        LOGGER.warning('road_browse vacuum failed (autovacuum will follow): %s', exc)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args()
    if not args.database_url:
        LOGGER.error("Missing --database-url or DATABASE_URL")
        return 2

    engine = make_engine(args.database_url)
    if getattr(args,'migrations_after_truncate',None) and not getattr(args,'delete_first',False):
        LOGGER.error('--migrations-after-truncate requires --delete-first')
        return 2
    if getattr(args,'delete_first',False):
        if args.replace or args.stage_only or args.skip_road_details or args.skip_road_search_refresh or args.refresh_road_search_only:
            LOGGER.error('--delete-first cannot combine with replace, stage-only or skip/refresh-only modes')
            return 2
        from pipeline.delete_first_roads import delete_first
        try:
            run,count=delete_first(engine,Path(args.input),args.coverage,args.region,args.backup_manifest,
                args.owner_approval_ref,args.simplify_tolerance,args.batch_size,args.resume_run,args.pg_restore,
                migrations=getattr(args,'migrations_after_truncate',None) or ())
            LOGGER.info('Delete-first run %s completed: %s roads',run,count)
            vacuum_browse(engine)
            return 0
        except Exception as exc:
            LOGGER.error('Delete-first failed: %s',exc)
            return 1
    if args.refresh_road_search_only:
        if getattr(args, 'replace', False):
            LOGGER.error('--refresh-road-search-only cannot be combined with --replace')
            return 2
        refresh_road_search(engine)
        vacuum_browse(engine)
        return 0

    if getattr(args, 'replace', False):
        if args.skip_road_details or args.skip_road_search_refresh:
            LOGGER.error('Replacement cannot skip details or the search refresh')
            return 2
        from pipeline.replace_roads import replace_dataset
        try:
            run_id, loaded = replace_dataset(engine, Path(args.input), args.coverage, args.region,
                args.simplify_tolerance, args.batch_size, resume_run=args.resume_run, stage_only=args.stage_only)
            LOGGER.info("Replacement run %s: %s rows%s", run_id, loaded, " staged only" if args.stage_only else " published")
            if not args.stage_only:
                vacuum_browse(engine)
            return 0
        except Exception as exc:
            LOGGER.error("Replacement failed: %s", exc)
            return 1
    if getattr(args, 'resume_run', None) or getattr(args, 'stage_only', False):
        LOGGER.error('--resume-run and --stage-only require --replace')
        return 2

    input_path = Path(args.input)
    if not input_path.exists():
        LOGGER.error("Input Parquet does not exist: %s", input_path)
        return 1

    highway_classes = [value.strip() for value in args.highways.split(",") if value.strip()]
    run_id = create_pipeline_run(
        engine,
        args.source_name,
        input_path,
        args.source_pbf_path,
        args.region,
        highway_classes,
        args.notes,
    )
    LOGGER.info("Created pipeline run %s", run_id)
    try:
        loaded = load_to_postgis(
            engine,
            iter_road_batches(input_path, args.batch_size),
            run_id,
            args.region,
            args.simplify_tolerance,
            args.skip_road_details,
            batch_size=args.batch_size,
            progress_interval=args.progress_interval,
            refresh_search=not args.skip_road_search_refresh,
        )
        if args.coverage:
            load_coverage(engine, args.coverage, run_id)
        finish_pipeline_run(engine, run_id, "completed", loaded)
        LOGGER.info("Loaded %s roads into PostGIS", loaded)
        vacuum_browse(engine)
        return 0
    except Exception as exc:
        LOGGER.exception("Load failed")
        finish_pipeline_run(engine, run_id, "failed", getattr(exc, "loaded_count", 0), notes=str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
