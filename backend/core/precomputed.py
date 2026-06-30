from pathlib import Path
import logging
import os
import geopandas as gpd

from . import road_repository
from .road_interest import is_interesting_road

DATA_PATH = Path(__file__).parent.parent / "data" / "precomputed_roads.parquet"

_cache = None  # module-level cache, populated on first load
_last_query_source = None
logger = logging.getLogger(__name__)


def get_data_source() -> str:
    return os.environ.get("SERPE_DATA_SOURCE", "postgis").strip().lower()


def is_postgis_enabled() -> bool:
    return get_data_source() == "postgis"


def parquet_fallback_enabled() -> bool:
    return os.environ.get("SERPE_ENABLE_PARQUET_FALLBACK", "false").strip().lower() in {"1", "true", "yes", "on"}


def get_last_query_source() -> str | None:
    return _last_query_source


def load_precomputed() -> gpd.GeoDataFrame | None:
    """Load precomputed roads from parquet. Returns None if file doesn't exist."""
    global _cache
    if _cache is not None:
        return _cache
    if not DATA_PATH.exists():
        return None
    _cache = gpd.read_parquet(DATA_PATH)
    return _cache


def query_precomputed(bbox: tuple, min_len_mi: float, min_speed_kph: float,
                      max_roads: int = 50):
    """
    Spatial + attribute filter on precomputed roads.

    bbox: (minx, miny, maxx, maxy) in WGS84 (EPSG:4326)
    Returns GeoDataFrame matching discover_top_roads() schema, or None if no coverage.
    """
    global _last_query_source
    _last_query_source = None
    if is_postgis_enabled():
        try:
            roads = road_repository.query_roads_by_bbox(
                bbox,
                min_len_mi=min_len_mi,
                min_speed_kph=min_speed_kph,
                max_roads=max_roads,
            )
            _last_query_source = "postgis"
            logger.info("Serving %s roads from PostGIS", len(roads))
            return roads
        except road_repository.PostGISQueryError:
            if not parquet_fallback_enabled():
                raise
            logger.warning("PostGIS query failed; falling back to local parquet", exc_info=True)

    gdf = load_precomputed()
    if gdf is None:
        return None

    minx, miny, maxx, maxy = bbox
    hits = gdf.cx[minx:maxx, miny:maxy]
    if len(hits) == 0:
        return None

    hits = hits[(hits['length_mi'] >= min_len_mi) & (hits['avg_speed_kph'] >= min_speed_kph)]
    hits = hits[
        hits.apply(
            lambda row: is_interesting_road(
                curvature_peak=row.get('curvature_peak'),
                fd_peak=row.get('fd_peak'),
                fd_overall=row.get('fd_overall'),
            ),
            axis=1,
        )
    ]
    if len(hits) == 0:
        return None

    _last_query_source = "precomputed"
    logger.info("Serving %s roads from parquet precomputed cache", len(hits))
    return hits.sort_values(['curvature_peak', 'curvature_avg', 'fd_peak', 'fd_overall'], ascending=False).head(max_roads)
