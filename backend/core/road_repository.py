"""PostGIS-backed road discovery repository."""

from __future__ import annotations

import json
import logging
import os
import time
import weakref
import threading
from uuid import UUID
from functools import lru_cache
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from .road_interest import min_interesting_complexity, min_interesting_curvature_peak
from . import score_config
from .section_config import SECTION_FIELDS
from .sections import display_ref

logger = logging.getLogger(__name__)
_capabilities = weakref.WeakKeyDictionary()
_capability_lock = threading.RLock()
CAPABILITY_TTL_SECONDS = 60
_datasets = weakref.WeakKeyDictionary()
_dataset_lock = threading.RLock()
DATASET_TTL_SECONDS = 60


class PostGISConfigError(RuntimeError):
    """Raised when PostGIS mode is enabled but required configuration is missing."""


class PostGISQueryError(RuntimeError):
    """Raised when a PostGIS query cannot be completed."""


def engine_url(database_url: str) -> str:
    """Normalize Render/local Postgres URLs for SQLAlchemy psycopg."""
    if database_url.startswith("postgresql://"):
        return database_url.replace("postgresql://", "postgresql+psycopg://", 1)
    if database_url.startswith("postgres://"):
        return database_url.replace("postgres://", "postgresql+psycopg://", 1)
    return database_url


def get_database_url() -> str | None:
    return os.environ.get("DATABASE_URL")


def is_configured() -> bool:
    return bool(get_database_url())


def statement_timeout_ms() -> int:
    return int(os.environ.get("SERPE_POSTGIS_STATEMENT_TIMEOUT_MS", "30000"))


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def discovery_candidate_limit(max_roads: int) -> int:
    multiplier = _env_int("SERPE_DISCOVERY_CANDIDATE_MULTIPLIER", 3)
    floor = _env_int("SERPE_DISCOVERY_CANDIDATE_FLOOR", 1500)
    cap = _env_int("SERPE_DISCOVERY_CANDIDATE_CAP", 3000)
    return max(max_roads, min(max(max_roads * multiplier, floor), cap))


def discovery_retry_candidate_limit(max_roads: int) -> int:
    cap = _env_int("SERPE_DISCOVERY_RETRY_CANDIDATE_CAP", 10000)
    return max(max_roads, cap)


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    database_url = get_database_url()
    if not database_url:
        raise PostGISConfigError("DATABASE_URL is required when SERPE_DATA_SOURCE=postgis")
    return create_engine(
        engine_url(database_url),
        future=True,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5, "options": f"-c statement_timeout={statement_timeout_ms()}"},
    )


def reset_engine_cache() -> None:
    """Clear the cached engine; intended for tests and environment changes."""
    get_engine.cache_clear()
    with _capability_lock:
        _capabilities.clear()
    with _dataset_lock:
        _datasets.clear()


def _as_dict(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        return json.loads(value)
    return dict(value)


def _coordinates_from_geojson(geometry: dict[str, Any] | None) -> list[list[float]]:
    if not geometry:
        return []
    geom_type = geometry.get("type")
    coordinates = geometry.get("coordinates") or []
    if geom_type == "LineString":
        return [[float(lon), float(lat)] for lon, lat, *rest in coordinates]
    if geom_type == "MultiLineString":
        flattened: list[list[float]] = []
        for part in coordinates:
            flattened.extend([[float(lon), float(lat)] for lon, lat, *rest in part])
        return flattened
    return []


def _center_from_row(row: Any, coords: list[list[float]]) -> list[float]:
    center_geojson = _as_dict(getattr(row, "center_geojson", None))
    center_coords = center_geojson.get("coordinates") if center_geojson else None
    if center_coords and len(center_coords) >= 2:
        return [float(center_coords[1]), float(center_coords[0])]
    if not coords:
        return [0.0, 0.0]
    return [
        sum(point[1] for point in coords) / len(coords),
        sum(point[0] for point in coords) / len(coords),
    ]


def _float_or_none(value: Any) -> float | None:
    if value is None:
        return None
    return float(value)


def road_summary_from_row(row: Any) -> dict[str, Any]:
    geometry = _as_dict(row.geometry)
    coords = _coordinates_from_geojson(geometry)
    result = {
        "id": str(row.id),
        "road_name": row.road_name,
        "length_mi": float(row.length_mi or 0),
        "avg_speed_kph": float(row.avg_speed_kph or 0),
        "fd_overall": float(row.fd_overall or 0),
        "fd_peak": float(row.fd_peak or 0),
        "curvature_avg": float(row.curvature_avg or 0),
        "curvature_peak": float(row.curvature_peak or 0),
        "geometry": {
            "coordinates": coords,
            "center": _center_from_row(row, coords),
        },
        "source": "postgis",
    }
    for field in ("score", "highway", "region"):
        value = getattr(row, field, None)
        if value is not None:
            result[field] = _float_or_none(value) if field == "score" else value
    if scored_row(row):
        for field in score_config.FLOAT_COLUMNS:
            result[field] = float(getattr(row, field))
        result['label_step'] = int(row.label_step)
        result['label'] = score_config.LABELS[int(row.label_step)-1]
        if score_config.SHOW_HAIRPINS:
            result['hairpin_count'] = int(row.hairpin_count)
    if section_row(row):
        result.update({key: getattr(row, key) for key in SECTION_FIELDS})
        ref=display_ref(getattr(row,'ref',None))
        if ref:result['subtitle']=ref+' · '+row.subtitle.rsplit(' · ',1)[-1]
    return result


def scored_row(row):
    return all(getattr(row, key, None) is not None for key in score_config.SCORE_COLUMNS)


def section_row(row):
    return all(getattr(row,key,None) is not None for key in SECTION_FIELDS
               if key not in ('prev_section_id','next_section_id'))


def _heatmap_from_json(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if isinstance(value, str):
        value = json.loads(value)
    if isinstance(value, list):
        return value
    return []


def road_details_from_row(row: Any) -> dict[str, Any]:
    summary = road_summary_from_row(row)
    metrics_json = _as_dict(getattr(row, "metrics", None)) or {}
    avg_speed_kph = summary["avg_speed_kph"]
    length_mi = summary["length_mi"]
    avg_speed_mph = avg_speed_kph * 0.621371 if avg_speed_kph else 0.0
    drive_time_min = (length_mi / avg_speed_mph) * 60 if avg_speed_mph else 0.0
    details = {
        "id": summary["id"],
        "road_name": summary["road_name"],
        "source": "postgis",
        "metrics": {
            "length_mi": length_mi,
            "avg_speed_mph": avg_speed_mph,
            "drive_time_min": drive_time_min,
            "fd_overall": float(metrics_json.get("fd_overall") or summary["fd_overall"]),
            "total_curvature": float(metrics_json.get("curvature_avg") or summary["curvature_avg"]),
            "peak_curvature": float(metrics_json.get("curvature_peak") or summary["curvature_peak"]),
        },
        "geometry": summary["geometry"],
        "heatmap": _heatmap_from_json(getattr(row, "heatmap_segments", None)),
    }
    if not scored_row(row) and metrics_json.get('turn_score_version') == 'turn-radius-v1':
        # A partial/unranked load must not leave scored colors on legacy rows.
        # Returning no stored map lets the existing API build its legacy map.
        details['heatmap'] = []
    if scored_row(row):
        details['metrics'].update({key: summary[key] for key in score_config.FLOAT_COLUMNS})
        details['metrics'].update(label_step=summary['label_step'], label=summary['label'])
        details['display_runs'] = metrics_json.get('display_runs') or []
        if score_config.SHOW_HAIRPINS:
            details['metrics']['hairpin_count'] = int(row.hairpin_count)
    if section_row(row):
        details.update({key: summary[key] for key in SECTION_FIELDS})
    return details


DISCOVERY_SQL = text(
    """
    with candidates as (
      select
        road_search.road_id as id,
        road_search.road_name,
        road_search.highway,
        road_search.region,
        road_search.length_mi,
        road_search.avg_speed_kph,
        road_search.fd_overall,
        road_search.fd_peak,
        road_search.curvature_avg,
        road_search.curvature_peak,
        road_search.score
      from road_search
      where road_search.bbox && ST_MakeEnvelope(:min_lon, :min_lat, :max_lon, :max_lat, 4326)
        and coalesce(road_search.length_mi, 0) >= :min_length_mi
        and coalesce(road_search.avg_speed_kph, 0) >= :min_speed_kph
        and (
          coalesce(road_search.curvature_peak, 0) >= :min_interesting_curvature_peak
          or coalesce(road_search.fd_peak, 1) >= :min_interesting_complexity
          or coalesce(road_search.fd_overall, 1) >= :min_interesting_complexity
        )
      order by road_search.curvature_peak desc nulls last,
               road_search.curvature_avg desc nulls last,
               road_search.score desc nulls last,
               road_search.fd_peak desc nulls last,
               road_search.fd_overall desc nulls last
      limit :candidate_limit
    )
    select
      candidates.id,
      candidates.road_name,
      candidates.highway,
      candidates.region,
      candidates.length_mi,
      candidates.avg_speed_kph,
      candidates.fd_overall,
      candidates.fd_peak,
      candidates.curvature_avg,
      candidates.curvature_peak,
      candidates.score,
      ST_AsGeoJSON(coalesce(roads.geom_simplified, roads.geom))::json as geometry,
      ST_AsGeoJSON(roads.center)::json as center_geojson
    from candidates
    join roads on roads.id = candidates.id
    where roads.geom && ST_MakeEnvelope(:min_lon, :min_lat, :max_lon, :max_lat, 4326)
      and ST_Intersects(roads.geom, ST_MakeEnvelope(:min_lon, :min_lat, :max_lon, :max_lat, 4326))
    order by candidates.curvature_peak desc nulls last,
             candidates.curvature_avg desc nulls last,
             candidates.score desc nulls last,
             candidates.fd_peak desc nulls last,
             candidates.fd_overall desc nulls last
    limit :max_roads
    """
)


DETAIL_SQL = text(
    """
    select
      r.id,
      r.road_name,
      r.highway,
      r.region,
      r.length_mi,
      r.avg_speed_kph,
      r.fd_overall,
      r.fd_peak,
      r.curvature_avg,
      r.curvature_peak,
      r.score,
      ST_AsGeoJSON(coalesce(d.full_geom, r.geom))::json as geometry,
      ST_AsGeoJSON(r.center)::json as center_geojson,
      d.heatmap_segments,
      d.metrics
    from roads r
    left join road_details d on d.road_id = r.id
    where (
      cast(:road_id as uuid) is not null
      and r.id = cast(:road_id as uuid)
    )
       or (
         cast(:road_id as uuid) is null
         and cast(:road_name as text) is not null
         and r.road_name = cast(:road_name as text)
       )
    order by r.curvature_peak desc nulls last,
             r.curvature_avg desc nulls last,
             r.score desc nulls last,
             r.fd_peak desc nulls last
    limit 1
    """
)


SCORE_CAPABILITIES_SQL = text("""
    select table_name,column_name from information_schema.columns
    where table_schema=current_schema() and table_name in ('roads','road_search')
""")


def available_columns(conn):
    engine = getattr(conn,'engine',None)
    now = time.monotonic()
    with _capability_lock:
        cached = _capabilities.get(engine) if engine is not None else None
        if cached and now-cached[0] < CAPABILITY_TTL_SECONDS:
            return cached[1]
        columns = {(getattr(r,'table_name',None),getattr(r,'column_name',None))
                   for r in conn.execute(SCORE_CAPABILITIES_SQL).all()}
        if engine is not None:
            _capabilities[engine] = (now,columns)
        return columns


def supports_turn_scores(conn, columns=None):
    """Probe instead of assuming Render applied migrations (it does not)."""
    columns = available_columns(conn) if columns is None else columns
    return all((table, field) in columns for table in ('roads', 'road_search')
               for field in score_config.SCORE_COLUMNS)


def supports_sections(columns):
    return all((table,key) in columns for table in ('roads','road_search') for key in SECTION_FIELDS)


def _valid_score_sql(alias):
    return '('+' and '.join(f'{alias}.{key} is not null' for key in score_config.SCORE_COLUMNS)+')'


def _scored_discovery_sql():
    source = str(DISCOVERY_SQL)
    source = source.replace('        road_search.score\n', '        road_search.score,\n'+
                            ',\n'.join(f'        road_search.{key}' for key in score_config.SCORE_COLUMNS)+'\n')
    source = source.replace('      candidates.score,\n', '      candidates.score,\n'+
                            ''.join(f'      candidates.{key},\n' for key in score_config.SCORE_COLUMNS))
    legacy_filter = '''(
          coalesce(road_search.curvature_peak, 0) >= :min_interesting_curvature_peak
          or coalesce(road_search.fd_peak, 1) >= :min_interesting_complexity
          or coalesce(road_search.fd_overall, 1) >= :min_interesting_complexity
        )'''
    ready = _valid_score_sql('road_search')
    source = source.replace(legacy_filter, f'(({ready} and road_search.label_step >= :min_step) or (not :strict_min_step and not {ready} and {legacy_filter}))')
    for alias in ('road_search', 'candidates'):
        valid = _valid_score_sql(alias)
        source = source.replace(f'order by {alias}.curvature_peak desc nulls last,',
            f'order by case when {valid} then {alias}.peak_density end desc nulls last,\n'
            f'             case when {valid} then {alias}.curvy_length_m end desc nulls last,\n'
            f'             {alias}.curvature_peak desc nulls last,')
    return text(source)


SCORED_DISCOVERY_SQL = _scored_discovery_sql()
SCORED_DETAIL_SQL = text(str(DETAIL_SQL).replace('      r.score,\n', '      r.score,\n'+
                        ''.join(f'      r.{key},\n' for key in score_config.SCORE_COLUMNS)).replace(
    'order by r.curvature_peak desc nulls last,',
    f'order by case when {_valid_score_sql("r")} then r.peak_density end desc nulls last,\n'
    '             r.curvature_peak desc nulls last,'))


def _with_sections(statement, detail=False):
    source = str(statement)
    if detail:
        source = source.replace('      r.score,\n','      r.score,\n'+''.join(f'      r.{key},\n' for key in SECTION_FIELDS))
        source = source.replace('    order by ', '    order by case when :road_id is not null then r.path_index end asc nulls last,\n'
            '             case when :road_id is not null then r.section_index end asc nulls last,\n')
    else:
        # score has a trailing comma only on the scored statement.
        marker = '        road_search.score'+(',' if statement is SCORED_DISCOVERY_SQL else '')+'\n'
        source = source.replace(marker,'        road_search.score,\n'+
            ',\n'.join(f'        road_search.{key}' for key in SECTION_FIELDS)+
            (',' if statement is SCORED_DISCOVERY_SQL else '')+'\n')
        source = source.replace('      candidates.score,\n','      candidates.score,\n'+''.join(f'      candidates.{key},\n' for key in SECTION_FIELDS))
    return text(source)


SECTION_DISCOVERY_SQL = _with_sections(DISCOVERY_SQL)
SECTION_SCORED_DISCOVERY_SQL = _with_sections(SCORED_DISCOVERY_SQL)
SECTION_DETAIL_SQL = _with_sections(DETAIL_SQL,detail=True)
SECTION_SCORED_DETAIL_SQL = _with_sections(SCORED_DETAIL_SQL,detail=True)


def query_roads_by_bbox(
    bbox: tuple[float, float, float, float],
    min_len_mi: float,
    min_speed_kph: float,
    max_roads: int = 50,
    min_step: int | None = None,
) -> list[dict[str, Any]]:
    min_lon, min_lat, max_lon, max_lat = bbox
    base_params = {
        "min_lon": min_lon,
        "min_lat": min_lat,
        "max_lon": max_lon,
        "max_lat": max_lat,
        "min_length_mi": min_len_mi,
        "min_speed_kph": min_speed_kph,
        "max_roads": max_roads,
        "min_interesting_curvature_peak": min_interesting_curvature_peak(),
        "min_interesting_complexity": min_interesting_complexity(),
        "min_step": 2 if min_step is None else min_step,
        "strict_min_step": min_step is not None,
    }
    candidate_limit = discovery_candidate_limit(max_roads)
    try:
        with get_engine().connect() as conn:
            columns = available_columns(conn)
            scored = supports_turn_scores(conn, columns)
            statement = (SECTION_SCORED_DISCOVERY_SQL if scored else SECTION_DISCOVERY_SQL) if supports_sections(columns) else (SCORED_DISCOVERY_SQL if scored else DISCOVERY_SQL)
            rows = conn.execute(statement, {**base_params, "candidate_limit": candidate_limit}).all()
            retry_candidate_limit = discovery_retry_candidate_limit(max_roads)
            if len(rows) < max_roads and candidate_limit < retry_candidate_limit:
                rows = conn.execute(statement, {**base_params, "candidate_limit": retry_candidate_limit}).all()
    except (SQLAlchemyError, PostGISConfigError) as exc:
        raise PostGISQueryError(f"PostGIS road discovery failed: {exc}") from exc
    return [road_summary_from_row(row) for row in rows]


def resolve_road_id(conn,identifier,section_capable=False):
    """Validate UUIDs in Python; text identities use existing indexed columns."""
    try:
        return str(UUID(str(identifier)))
    except ValueError:
        pass
    row=conn.execute(text('select id from roads where stable_id=:identifier'),{'identifier':identifier}).first()
    if row is not None:return str(row.id)
    if section_capable:
        row=conn.execute(text('''select id from roads where path_id=:identifier or stretch_id=:identifier
          order by path_index,section_index,stable_id limit 1'''),{'identifier':identifier}).first()
    return str(row.id) if row is not None else None


def get_road_details(road_id: str | None = None, road_name: str | None = None) -> dict[str, Any] | None:
    if not road_id and not road_name:
        raise ValueError("road_id or road_name is required")
    try:
        with get_engine().connect() as conn:
            columns = available_columns(conn)
            scored = supports_turn_scores(conn, columns)
            statement = (SECTION_SCORED_DETAIL_SQL if scored else SECTION_DETAIL_SQL) if supports_sections(columns) else (SCORED_DETAIL_SQL if scored else DETAIL_SQL)
            resolved=resolve_road_id(conn,road_id,supports_sections(columns)) if road_id else None
            if road_id and resolved is None:return None
            row = conn.execute(statement, {"road_id": resolved, "road_name": road_name}).first()
    except (SQLAlchemyError, PostGISConfigError) as exc:
        raise PostGISQueryError(f"PostGIS road detail lookup failed: {exc}") from exc
    if row is None:
        return None
    return road_details_from_row(row)


def get_coverage():
    """Optional P3 capability: old and unpopulated schemas have no coverage."""
    try:
        with get_engine().connect() as conn:
            exists = conn.execute(text("select to_regclass('coverage_areas')")).scalar_one()
            if exists is None:
                return {'available': False, 'type': 'FeatureCollection', 'features': []}
            rows = conn.execute(text('select name,ST_AsGeoJSON(geom)::json as geometry,properties from coverage_areas order by name')).all()
    except (SQLAlchemyError,PostGISConfigError) as exc:
        raise PostGISQueryError(f'PostGIS coverage lookup failed: {exc}') from exc
    return {'available': bool(rows), 'type': 'FeatureCollection', 'features': [
        {'type':'Feature','geometry':_as_dict(r.geometry),'properties':{**(_as_dict(r.properties) or {}),'name':r.name}} for r in rows]}


def _dataset_status(conn):
    """Cache the costly exact census; publication invalidates via small coverage rows.

    Manual/legacy edits without a coverage update are reflected within 60 seconds.
    Keep the actual connectivity probe outside this cache.
    """
    with _dataset_lock:
        tables = conn.execute(text("select to_regclass('roads'),to_regclass('coverage_areas')")).one()
        token = (tables[0], tables[1], tuple(conn.execute(text(
            'select name,pipeline_run_id,xmin::text from coverage_areas order by name'
        )).all()) if tables[1] else ())
        cached = _datasets.get(conn.engine)
        now = time.monotonic()
        if cached and cached[1] == token and now-cached[0] < DATASET_TTL_SECONDS:
            return dict(cached[2]) if cached[2] is not None else None
        dataset = None
        if tables[0]:
            row = conn.execute(text('''select count(*) as road_count,
              count(*) filter(where pipeline_run_id is null) as untracked_roads,
              coalesce(array_remove(array_agg(distinct pipeline_run_id::text),null),'{}'::text[]) as runs,
              coalesce(array_remove(array_agg(distinct region),null),'{}'::text[]) as regions from roads''')).one()
            dataset = {'road_count':row.road_count, 'pipeline_run_id':row.runs[0] if len(row.runs)==1 and not row.untracked_roads else None,
                       'mixed_runs':len(row.runs)>1 or bool(row.runs and row.untracked_roads),
                       'untracked_roads':row.untracked_roads, 'regions':row.regions,
                       'observed_at':time.time(), 'cache_ttl_seconds':DATASET_TTL_SECONDS}
        _datasets[conn.engine] = (time.monotonic(),token,dataset)
        return dict(dataset) if dataset is not None else None


def health_check() -> dict[str, Any]:
    configured = is_configured()
    if not configured:
        return {"configured": False, "available": False, "error": "DATABASE_URL is not set"}
    try:
        with get_engine().connect() as conn:
            conn.execute(text("select 1")).scalar_one()
            dataset = _dataset_status(conn)
        return {"configured": True, "available": True, "dataset":dataset}
    except Exception as exc:
        logger.warning("PostGIS health check failed: %s", exc)
        return {"configured": True, "available": False, "error": exc.__class__.__name__}
