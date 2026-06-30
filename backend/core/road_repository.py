"""PostGIS-backed road discovery repository."""

from __future__ import annotations

import json
import logging
import os
from functools import lru_cache
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from .road_interest import min_interesting_complexity, min_interesting_curvature_peak

logger = logging.getLogger(__name__)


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
    return result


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
    return {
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


def query_roads_by_bbox(
    bbox: tuple[float, float, float, float],
    min_len_mi: float,
    min_speed_kph: float,
    max_roads: int = 50,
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
    }
    candidate_limit = discovery_candidate_limit(max_roads)
    try:
        with get_engine().connect() as conn:
            rows = conn.execute(DISCOVERY_SQL, {**base_params, "candidate_limit": candidate_limit}).all()
            retry_candidate_limit = discovery_retry_candidate_limit(max_roads)
            if len(rows) < max_roads and candidate_limit < retry_candidate_limit:
                rows = conn.execute(DISCOVERY_SQL, {**base_params, "candidate_limit": retry_candidate_limit}).all()
    except (SQLAlchemyError, PostGISConfigError) as exc:
        raise PostGISQueryError(f"PostGIS road discovery failed: {exc}") from exc
    return [road_summary_from_row(row) for row in rows]


def get_road_details(road_id: str | None = None, road_name: str | None = None) -> dict[str, Any] | None:
    if not road_id and not road_name:
        raise ValueError("road_id or road_name is required")
    try:
        with get_engine().connect() as conn:
            row = conn.execute(DETAIL_SQL, {"road_id": road_id, "road_name": road_name}).first()
    except (SQLAlchemyError, PostGISConfigError) as exc:
        raise PostGISQueryError(f"PostGIS road detail lookup failed: {exc}") from exc
    if row is None:
        return None
    return road_details_from_row(row)


def health_check() -> dict[str, Any]:
    configured = is_configured()
    if not configured:
        return {"configured": False, "available": False, "error": "DATABASE_URL is not set"}
    try:
        with get_engine().connect() as conn:
            conn.execute(text("select 1")).scalar_one()
        return {"configured": True, "available": True}
    except Exception as exc:
        logger.warning("PostGIS health check failed: %s", exc)
        return {"configured": True, "available": False, "error": exc.__class__.__name__}
