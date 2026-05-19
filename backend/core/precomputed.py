from pathlib import Path
import geopandas as gpd

DATA_PATH = Path(__file__).parent.parent / "data" / "precomputed_roads.parquet"

_cache = None  # module-level cache, populated on first load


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
                      max_roads: int = 50) -> gpd.GeoDataFrame | None:
    """
    Spatial + attribute filter on precomputed roads.

    bbox: (minx, miny, maxx, maxy) in WGS84 (EPSG:4326)
    Returns GeoDataFrame matching discover_top_roads() schema, or None if no coverage.
    """
    gdf = load_precomputed()
    if gdf is None:
        return None

    minx, miny, maxx, maxy = bbox
    hits = gdf.cx[minx:maxx, miny:maxy]
    if len(hits) == 0:
        return None

    hits = hits[(hits['length_mi'] >= min_len_mi) & (hits['avg_speed_kph'] >= min_speed_kph)]
    if len(hits) == 0:
        return None

    return hits.sort_values(['fd_peak', 'fd_overall'], ascending=False).head(max_roads)
