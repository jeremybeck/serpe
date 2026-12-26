from flask import Flask, request, jsonify
from flask_cors import CORS
import osmnx as ox
import folium
import numpy as np
import matplotlib.colors as mcolors
from pyproj import Transformer
import json
from shapely.geometry import LineString, Point, MultiLineString
import time
import logging
import os
import pickle
import hashlib
import pandas as pd
import geopandas as gpd
import sys
import psutil
import gc

# Add the backend directory to the path
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))

from core.fetch_roads import get_graph, get_named_edges, extract_road_geometry
from core.fractal import resample, fractal_dim, total_absolute_curvature, peak_curvature_density
from core.discover import discover_top_roads
from core.trip_planner import find_route_with_fun_roads, get_trip_summary
from core.trip_planner_v2 import find_route_with_fun_roads_external, get_trip_summary_external
from core import road_repository
from core.geocoding_service import GeocodingError, geocode_place_bounds
from core.precomputed import (
    get_data_source,
    get_last_query_source,
    is_postgis_enabled,
    parquet_fallback_enabled,
    query_precomputed,
)

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = Flask(__name__)

DEFAULT_CORS_ORIGINS = [
    "http://localhost:3000",
    "https://serpe-dev.onrender.com",
    "*",
]


def get_cors_origins():
    configured_origins = os.environ.get("SERPE_CORS_ORIGINS")
    if not configured_origins:
        return DEFAULT_CORS_ORIGINS
    origins = [origin.strip() for origin in configured_origins.split(",") if origin.strip()]
    return origins or DEFAULT_CORS_ORIGINS


CORS(app, origins=get_cors_origins())

# Global state (in production, use Redis or database)
road_data = {
    'G': None,
    'edges': None,
    'last_place': None,
    'bounds': None,
    'cache_dir': 'cache'
}

CURVATURE_HEATMAP_MAX = 0.015

# Ensure cache directory exists
os.makedirs(road_data['cache_dir'], exist_ok=True)


@app.before_request
def validate_runtime_config():
    """Fail clearly in production-like PostGIS mode when DATABASE_URL is missing."""
    if request.endpoint == "get_status":
        return None
    if is_postgis_enabled() and not parquet_fallback_enabled() and not road_repository.is_configured():
        return jsonify({'error': 'DATABASE_URL is required when SERPE_DATA_SOURCE=postgis'}), 500
    return None


def get_cache_path(place: str) -> str:
    """Generate cache file path for a place"""
    place_hash = hashlib.md5(place.encode()).hexdigest()
    return os.path.join(road_data['cache_dir'], f"{place_hash}.pkl")


def get_memory_usage():
    """Get current memory usage in MB"""
    process = psutil.Process(os.getpid())
    return process.memory_info().rss / 1024 / 1024


def is_roads_loaded() -> bool:
    if is_postgis_enabled():
        return road_data['bounds'] is not None
    return road_data['G'] is not None and road_data['edges'] is not None


def parse_bbox(value) -> tuple[float, float, float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise ValueError("bbox must be [min_lon, min_lat, max_lon, max_lat]")
    min_lon, min_lat, max_lon, max_lat = [float(part) for part in value]
    if min_lon >= max_lon or min_lat >= max_lat:
        raise ValueError("bbox must be ordered as [min_lon, min_lat, max_lon, max_lat]")
    return min_lon, min_lat, max_lon, max_lat


def build_curvature_heatmap(coords_ll, xs, ys, window_len):
    """
    Build display-ready heatmap segments.

    Each output segment is one visible span between adjacent road points. The
    color is based on curvature from a centered local window, which avoids
    drawing heavily overlapping sliding-window polylines on the frontend.
    """
    if len(coords_ll) < 2 or len(xs) < 2 or len(ys) < 2:
        return []

    half_window = max(1, window_len // 2)
    values = []

    for i in range(len(xs) - 1):
        start = max(0, i - half_window + 1)
        end = min(len(xs), i + half_window + 2)

        if end - start < 3:
            if start == 0:
                end = min(len(xs), 3)
            else:
                start = max(0, end - 3)

        seg_x = xs[start:end]
        seg_y = ys[start:end]
        curvature = total_absolute_curvature(seg_x, seg_y) if len(seg_x) >= 3 else 0.0
        fd = fractal_dim(seg_x, seg_y) if len(seg_x) >= 2 else 1.0
        values.append((curvature, fd))

    curvatures = np.array([curvature for curvature, _ in values], dtype=float)
    curv_min = float(np.min(curvatures))
    curv_max = float(np.max(curvatures))
    scores = np.clip(curvatures / CURVATURE_HEATMAP_MAX, 0, 1)

    cmap = mcolors.LinearSegmentedColormap.from_list(
        "curvature_heatmap",
        [
            (0.00, "#2563eb"),
            (0.15, "#7c3aed"),
            (0.45, "#facc15"),
            (0.72, "#f97316"),
            (1.00, "#dc2626"),
        ],
    )

    heatmap_data = []
    for i, ((curvature, fd), score) in enumerate(zip(values, scores)):
        lon1, lat1 = coords_ll[i]
        lon2, lat2 = coords_ll[i + 1]
        heatmap_data.append({
            'coordinates': [(float(lat1), float(lon1)), (float(lat2), float(lon2))],
            'fd': float(fd),
            'curvature': float(curvature),
            'curvature_score': float(score),
            'curvature_scale_max': CURVATURE_HEATMAP_MAX,
            'color': mcolors.to_hex(cmap(float(score)))
        })

    logger.info(
        "Generated %s curvature heatmap segments; curvature range %.6f to %.6f",
        len(heatmap_data),
        curv_min,
        curv_max,
    )
    return heatmap_data

def optimize_for_memory(place: str) -> float:
    """Determine optimal search radius based on place size and available memory"""
    # Start with smaller radius for memory-constrained environments
    base_radius = 40000  # 20km instead of 40k
    
    return base_radius

def load_graph_with_cache(place: str, dist_m: float = None):
    """Load graph with caching and memory optimization"""
    if dist_m is None:
        dist_m = optimize_for_memory(place)
    
    cache_path = get_cache_path(place)
    
    # Try to load from cache first
    if os.path.exists(cache_path):
        try:
            logger.info(f"Loading cached graph for {place}")
            with open(cache_path, 'rb') as f:
                cached_data = pickle.load(f)
                return cached_data
        except Exception as e:
            logger.warning(f"Failed to load cache: {e}")
    
    # Load fresh data with memory monitoring
    try:
        logger.info(f"Loading fresh graph for {place} (radius: {dist_m/1000:.1f}km)")
        logger.info(f"Memory before loading: {get_memory_usage():.1f}MB")
        
        start_time = time.time()
        
        # Force garbage collection before loading
        gc.collect()
        
        G = get_graph(place, dist_m)
        if G is None:
            return None
        
        logger.info(f"Graph loaded, memory: {get_memory_usage():.1f}MB")
        
        # Simplify graph to reduce memory usage (only if not already simplified)
        try:
            if not G.graph.get('simplified', False):
                G = ox.simplify_graph(G)
                logger.info(f"Graph simplified, memory: {get_memory_usage():.1f}MB")
            else:
                logger.info("Graph already simplified; skipping simplify step")
        except Exception as simplify_error:
            logger.warning(f"Skipping simplify due to error: {simplify_error}")
        
        # Add speed data (this can be memory intensive)
        G = ox.add_edge_speeds(G)
        G = ox.add_edge_travel_times(G)
        
        logger.info(f"Speed data added, memory: {get_memory_usage():.1f}MB")
        
        load_time = time.time() - start_time
        logger.info(f"Graph loaded in {load_time:.2f}s, final memory: {get_memory_usage():.1f}MB")
        
        # Cache the result
        try:
            with open(cache_path, 'wb') as f:
                pickle.dump(G, f)
            logger.info(f"Cached graph to {cache_path}")
        except Exception as e:
            logger.warning(f"Failed to cache graph: {e}")
        
        return G
        
    except Exception as e:
        logger.error(f"Error loading graph: {e}")
        return None


def get_unique_road_names(edges):
    """Get unique road names, handling both strings and lists"""
    unique_names = set()
    
    for name in edges['name'].dropna():
        if isinstance(name, list):
            unique_names.update(name)
        else:
            unique_names.add(name)
    
    return sorted(list(unique_names))


def get_filtered_edges(G, min_length_m: float = 50):
    """Get named edges with original, inclusive filtering"""
    edges = get_named_edges(G)
    
    # Only filter by minimum length, keep all named roads
    edges = edges[edges['length'] >= min_length_m]
    
    logger.info(f"Filtered to {len(edges)} edges")
    return edges


def _serialize_roads(roads_gdf, max_roads: int = None) -> list:
    """Convert a roads GeoDataFrame (discover_top_roads schema) to a JSON-serializable list."""
    results = []
    for idx, row in roads_gdf.iterrows():
        geom = row['geometry']
        if isinstance(geom, MultiLineString):
            coords = []
            for part in geom.geoms:
                coords.extend(list(part.coords))
        elif isinstance(geom, LineString):
            coords = list(geom.coords)
        else:
            try:
                if hasattr(geom, 'coords'):
                    coords = list(geom.coords)
                elif hasattr(geom, 'geoms'):
                    coords = []
                    for part in geom.geoms:
                        if hasattr(part, 'coords'):
                            coords.extend(list(part.coords))
                else:
                    logger.warning(f"Cannot extract coordinates from geometry type {type(geom)} for road {row['road_name']}")
                    continue
            except Exception as e:
                logger.warning(f"Error extracting coordinates for road {row['road_name']}: {e}")
                continue

        results.append({
            'road_name': row['road_name'],
            'length_mi': float(row['length_mi']),
            'avg_speed_kph': float(row['avg_speed_kph']),
            'fd_overall': float(row['fd_overall']),
            'fd_peak': float(row['fd_peak']),
            'curvature_avg': float(row['curvature_avg']),
            'curvature_peak': float(row['curvature_peak']),
            'geometry': {
                'coordinates': coords,
                'center': [float(np.mean([pt[1] for pt in coords])), float(np.mean([pt[0] for pt in coords]))]
            }
        })

    if max_roads and len(results) > max_roads:
        results = results[:max_roads]
    return results


def _serialize_precomputed_result(roads, max_roads: int = None) -> list:
    """Return precomputed/PostGIS road results in API-ready shape."""
    if isinstance(roads, list):
        return roads[:max_roads] if max_roads else roads
    return _serialize_roads(roads, max_roads=max_roads)


def _add_heatmap_if_missing(details: dict) -> dict:
    if details.get("heatmap"):
        return details
    coords = details.get("geometry", {}).get("coordinates") or []
    if len(coords) < 2:
        details["heatmap"] = []
        return details
    try:
        coords_ll = resample(coords, spacing_m=10)
        transform_to_m = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
        coords_m = [transform_to_m.transform(lon, lat) for lon, lat in coords_ll]
        xs = np.array([pt[0] for pt in coords_m])
        ys = np.array([pt[1] for pt in coords_m])
        window_len = min(50, max(20, len(xs) // 10))
        details["geometry"]["coordinates"] = coords_ll
        details["heatmap"] = build_curvature_heatmap(coords_ll, xs, ys, window_len)
    except Exception:
        logger.warning("Failed to generate PostGIS road-detail heatmap", exc_info=True)
        details["heatmap"] = []
    return details


def _postgis_detail_or_error(road_id: str | None, road_name: str | None):
    try:
        details = road_repository.get_road_details(road_id=road_id, road_name=road_name)
    except road_repository.PostGISQueryError as exc:
        if not parquet_fallback_enabled():
            return None, (jsonify({"error": str(exc)}), 500)
        logger.warning("PostGIS road detail lookup failed; falling back to loaded road network", exc_info=True)
        return None, None
    if details is None:
        return None, None
    return _add_heatmap_if_missing(details), None


def discover_roads_optimized(G, edges, min_len: float, min_speed: float,
                           peak_window: float, max_roads: int = 50):
    """
    Original road discovery approach that properly joins segments
    """
    logger.info(f"Starting discovery with original approach")
    start_time = time.time()
    
    # Debug: Check what roads are available
    unique_names = get_unique_road_names(edges)
    logger.info(f"Total unique road names found: {len(unique_names)}")
    
    # Look for CO-92 specifically
    co92_edges = edges[edges['name'].str.contains('CO-92', na=False) | edges['ref'].str.contains('CO-92', na=False)]
    logger.info(f"CO-92 edges found: {len(co92_edges)}")
    if len(co92_edges) > 0:
        logger.info(f"CO-92 edge names: {co92_edges['name'].unique()}")
        logger.info(f"CO-92 edge refs: {co92_edges['ref'].unique()}")
    
    # Use the original approach from discover.py
    from core.discover import discover_top_roads
    
    # Convert min_speed from mph to kph if needed
    min_speed_kph = min_speed if min_speed > 50 else min_speed * 1.60934
    
    logger.info(f"Discovery parameters: min_len={min_len}mi, min_speed={min_speed_kph}kph, peak_window={peak_window}mi")
    
    # Call the original discovery function
    roads_gdf = discover_top_roads(
        G=G,
        edges=edges,
        min_len_mi=min_len,
        min_speed_kph=min_speed_kph,
        peak_window_mi=peak_window
    )
    
    logger.info(f"Discovery returned {len(roads_gdf)} roads")
    
    # Check if CO-92 is in the results
    co92_results = roads_gdf[roads_gdf['road_name'].str.contains('CO-92', na=False)]
    if len(co92_results) > 0:
        logger.info(f"CO-92 found in results: {co92_results[['road_name', 'length_mi', 'fd_overall', 'fd_peak', 'total_curvature']].to_dict('records')}")
    else:
        logger.info("CO-92 NOT found in discovery results")
    
    results = _serialize_roads(roads_gdf, max_roads=max_roads)

    discovery_time = time.time() - start_time
    logger.info(f"Discovery completed in {discovery_time:.2f}s, found {len(results)} roads")
    
    return results


@app.route('/api/load-roads', methods=['POST'])
def load_roads():
    """Load road network for a given place with memory optimization"""
    data = request.get_json()
    place = data.get('place', 'Golden, CO, USA')
    dist_m = data.get('dist_m')  # Let the function determine optimal radius
    min_len = data.get('min_len', 0)
    min_speed = data.get('min_speed', 0)
    max_roads = data.get('max_roads', 1000)
    
    try:
        if is_postgis_enabled():
            logger.info("PostGIS mode enabled; loading road bounds without OSMnx graph")
            try:
                bounds = geocode_place_bounds(place)
            except GeocodingError as exc:
                logger.warning("Geocoding failed for %s: %s", place, exc)
                return jsonify({'error': str(exc)}), exc.status_code
            min_speed_kph = min_speed if min_speed > 50 else min_speed * 1.60934
            roads = road_repository.query_roads_by_bbox(
                bounds,
                min_len_mi=min_len,
                min_speed_kph=min_speed_kph,
                max_roads=max_roads,
            )
            road_data['G'] = None
            road_data['edges'] = None
            road_data['bounds'] = bounds
            road_data['last_place'] = place
            return jsonify({
                'success': True,
                'message': 'Road bounds loaded successfully from PostGIS',
                'place': place,
                'bounds': bounds,
                'node_count': None,
                'edge_count': len(roads),
                'named_roads': len({road.get('road_name') for road in roads if road.get('road_name')}),
                'roads': roads,
                'source': 'postgis',
            })

        logger.info(f"Memory before loading roads: {get_memory_usage():.1f}MB")
        
        G = load_graph_with_cache(place, dist_m)
        if G is None:
            return jsonify({'error': f"Could not load network for '{place}'"}), 400
        
        # Get filtered edges
        edges = get_filtered_edges(G)
        
        road_data['G'] = G
        road_data['edges'] = edges
        road_data['bounds'] = None
        road_data['last_place'] = place
        
        logger.info(f"Memory after loading roads: {get_memory_usage():.1f}MB")
        
        return jsonify({
            'success': True,
            'message': 'Road network loaded successfully',
            'place': place,
            'node_count': len(G.nodes),
            'edge_count': len(G.edges),
            'named_roads': len(get_unique_road_names(edges)),
            'search_radius_km': optimize_for_memory(place)
        })
    except Exception as e:
        logger.error(f"Error loading roads: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/road-names', methods=['GET'])
def get_road_names():
    """Get list of available road names"""
    if road_data['edges'] is None:
        return jsonify({'error': 'No road network loaded'}), 400
    
    edges = road_data['edges']
    names = get_unique_road_names(edges)
    
    return jsonify({'road_names': names})

@app.route('/api/discover-roads', methods=['POST'])
def discover_roads():
    """Discover top twisty roads with optimized processing"""
    data = request.get_json() or {}
    requested_bbox = data.get('bbox')
    if not is_roads_loaded() and not (is_postgis_enabled() and requested_bbox is not None):
        return jsonify({'error': 'No road network loaded'}), 400

    min_len = data.get('min_len', 5.0)
    min_speed = data.get('min_speed', 20.0)
    peak_window = data.get('peak_window', 1.0)
    max_roads = data.get('max_roads', 50)  # Limit for performance
    score_filters = {}
    if 'min_step' in data:
        try:
            step = int(data['min_step'])
        except (TypeError, ValueError):
            return jsonify({'error': 'min_step must be an integer from 1 to 5'}), 400
        if step not in range(1, 6) or str(step) != str(data['min_step']):
            return jsonify({'error': 'min_step must be an integer from 1 to 5'}), 400
        score_filters['min_step'] = step
    
    try:
        if is_postgis_enabled():
            try:
                bounds = parse_bbox(requested_bbox) if requested_bbox is not None else road_data['bounds']
            except ValueError as exc:
                return jsonify({'error': str(exc)}), 400
            min_speed_kph = min_speed if min_speed > 50 else min_speed * 1.60934
            roads = road_repository.query_roads_by_bbox(
                bounds,
                min_len_mi=min_len,
                min_speed_kph=min_speed_kph,
                max_roads=max_roads,
                **score_filters,
            )
            logger.info("Serving %s roads from PostGIS", len(roads))
            return jsonify({'roads': roads, 'source': 'postgis'})

        # Fast path: serve from precomputed parquet if available for this area
        bounds = road_data['edges'].total_bounds  # (minx, miny, maxx, maxy) in EPSG:4326
        min_speed_kph = min_speed if min_speed > 50 else min_speed * 1.60934
        precomp = query_precomputed(tuple(bounds), min_len_mi=min_len,
                                    min_speed_kph=min_speed_kph, max_roads=max_roads)
        if precomp is not None:
            roads = _serialize_precomputed_result(precomp, max_roads=max_roads)
            source = get_last_query_source() or 'precomputed'
            logger.info("Serving %s roads from %s", len(roads), source)
            return jsonify({'roads': roads, 'source': source})

        # Fall back to live OSMnx computation
        roads = discover_roads_optimized(
            road_data['G'],
            edges=road_data['edges'],
            min_len=min_len,
            min_speed=min_speed,
            peak_window=peak_window,
            max_roads=max_roads
        )

        return jsonify({'roads': roads})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/road-details', methods=['POST'])
def get_road_details():
    """Get detailed information and geometry for a specific road, including focus area."""
    data = request.get_json()
    road_id = data.get('id') or data.get('road_id')
    road_name = data.get('road_name')
    
    if not road_id and not road_name:
        return jsonify({'error': 'Road id or road name is required'}), 400

    if is_postgis_enabled():
        details, error_response = _postgis_detail_or_error(road_id, road_name)
        if error_response is not None:
            return error_response
        if details is not None:
            return jsonify(details)

    if road_data['G'] is None or road_data['edges'] is None:
        return jsonify({'error': 'No road network loaded'}), 400
    if not road_name:
        return jsonify({'error': 'Road name is required for loaded road network fallback'}), 400
    
    try:
        edges = road_data['edges']
        G = road_data['G']
        
        # Extract geometry
        geom = extract_road_geometry(G, edges, road_name)
        if geom is None:
            return jsonify({'error': 'No geometry found for this road'}), 404
        
        # Get coordinates
        coords = []
        if isinstance(geom, MultiLineString):
            for part in geom.geoms:
                coords.extend(list(part.coords))
        elif isinstance(geom, LineString):
            coords.extend(list(geom.coords))
        else:
            # Handle other geometry types safely
            try:
                if hasattr(geom, 'coords'):
                    coords.extend(list(geom.coords))
                elif hasattr(geom, 'geoms'):
                    for part in geom.geoms:
                        if hasattr(part, 'coords'):
                            coords.extend(list(part.coords))
                else:
                    return jsonify({'error': f'Cannot extract coordinates from geometry type {type(geom)}'}), 500
            except Exception as e:
                return jsonify({'error': f'Error extracting coordinates: {e}'}), 500
        
        coords = resample(coords, spacing_m=10)
        
        # Calculate metrics
        mask = lambda v: (road_name in v) if isinstance(v, list) else (v == road_name)
        road_edges = edges[edges['name'].apply(mask) | edges['ref'].apply(mask)]
        
        length_m = road_edges['length'].sum()
        length_mi = length_m * 0.000621371
        avg_kph = road_edges['speed_kph'].dropna().mean()
        avg_mph = avg_kph * 0.621371
        time_min = road_edges['travel_time'].sum() / 60.0
        

        
        # Calculate fractal dimensions
        coords_ll = coords
        transform_to_m = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
        coords_m = [transform_to_m.transform(lon, lat) for lon, lat in coords_ll]
        xs = np.array([pt[0] for pt in coords_m])
        ys = np.array([pt[1] for pt in coords_m])
        
        fd_overall = fractal_dim(xs, ys)
        
        # Calculate curvature metrics
        curv_avg = total_absolute_curvature(xs, ys)

        # Use an adaptive local window for both peak curvature and heatmap
        # coloring. Points are resampled at roughly 10m, so this window is
        # approximately 200-500m depending on road length.
        window_len = min(50, max(20, len(xs) // 10))
        curv_peak = peak_curvature_density(xs, ys, window_pts=window_len)
        heatmap_data = build_curvature_heatmap(coords_ll, xs, ys, window_len)
        
        return jsonify({
            'road_name': road_name,
            'metrics': {
                'length_mi': float(length_mi),
                'avg_speed_mph': float(avg_mph),
                'drive_time_min': float(time_min),
                'fd_overall': float(fd_overall),
                'total_curvature': float(curv_avg),
                'peak_curvature': float(curv_peak)
            },
            'geometry': {
                'coordinates': coords,
                'center': [float(np.mean([pt[1] for pt in coords])), float(np.mean([pt[0] for pt in coords]))]
            },
            'heatmap': heatmap_data
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/coverage', methods=['GET'])
def get_coverage():
    if not is_postgis_enabled():
        return jsonify({'available':False,'type':'FeatureCollection','features':[]})
    try:
        return jsonify(road_repository.get_coverage())
    except road_repository.PostGISQueryError as exc:
        logger.error('Coverage query failed: %s', exc)
        return jsonify({'error':'Coverage is temporarily unavailable'}), 503


@app.route('/api/status', methods=['GET'])
def get_status():
    """Get current application status"""
    data_source = get_data_source()
    postgis_status = road_repository.health_check() if data_source == "postgis" else {
        "configured": road_repository.is_configured(),
        "available": False,
    }
    return jsonify({
        'loaded': is_roads_loaded(),
        'last_place': road_data['last_place'],
        'bounds': road_data['bounds'],
        'cache_dir': road_data['cache_dir'],
        'data_source': data_source,
        'postgis': {
            'enabled': data_source == 'postgis',
            'configured': postgis_status.get('configured', False),
            'available': postgis_status.get('available', False),
            'error': postgis_status.get('error'),
        }
    })

@app.route('/api/clear-cache', methods=['POST'])
def clear_cache():
    """Clear the graph cache"""
    try:
        cache_files = [f for f in os.listdir(road_data['cache_dir']) if f.endswith('.pkl')]
        for file in cache_files:
            os.remove(os.path.join(road_data['cache_dir'], file))
        return jsonify({'message': f'Cleared {len(cache_files)} cached files'})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/all-roads', methods=['GET'])
def get_all_roads():
    """Get all available roads with basic information and geometries"""
    if not is_roads_loaded():
        return jsonify({'error': 'No road network loaded'}), 400
    
    try:
        if is_postgis_enabled():
            roads = road_repository.query_roads_by_bbox(
                road_data['bounds'],
                min_len_mi=0,
                min_speed_kph=0,
                max_roads=1000,
            )
            logger.info("Serving %s all-road preview roads from PostGIS", len(roads))
            return jsonify({'roads': roads, 'source': 'postgis'})

        edges = road_data['edges']
        G = road_data['G']
        
        # Get unique road names
        unique_names = get_unique_road_names(edges)
        roads = []
        
        for name in unique_names:
            try:
                # Extract geometry
                geom = extract_road_geometry(G, edges, name)
                if geom is None:
                    continue
                
                # Get basic metrics
                def match(val):
                    if isinstance(val, list):
                        return name in val
                    return val == name
                
                road_edges = edges[edges['name'].apply(match) | edges['ref'].apply(match)]
                length_m = road_edges['length'].sum()
                length_mi = length_m * 0.000621371
                avg_speed = road_edges['speed_kph'].mean()
                
                # Get coordinates
                coords = []
                if isinstance(geom, MultiLineString):
                    for part in geom.geoms:
                        coords.extend(list(part.coords))
                elif isinstance(geom, LineString):
                    coords.extend(list(geom.coords))
                else:
                    # Handle other geometry types safely
                    try:
                        if hasattr(geom, 'coords'):
                            coords.extend(list(geom.coords))
                        elif hasattr(geom, 'geoms'):
                            for part in geom.geoms:
                                if hasattr(part, 'coords'):
                                    coords.extend(list(part.coords))
                        else:
                            return jsonify({'error': f'Cannot extract coordinates from geometry type {type(geom)}'}), 500
                    except Exception as e:
                        return jsonify({'error': f'Error extracting coordinates: {e}'}), 500
                
                roads.append({
                    'road_name': name,
                    'length_mi': float(length_mi),
                    'avg_speed_kph': float(avg_speed),
                    'geometry': {
                        'coordinates': coords,
                        'center': [float(np.mean([pt[1] for pt in coords])), float(np.mean([pt[0] for pt in coords]))]
                    }
                })
                
            except Exception as e:
                logger.warning(f"Error processing road {name}: {e}")
                continue
        
        return jsonify({'roads': roads})
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/plan-trip', methods=['POST'])
def plan_trip():
    """Plan a trip with fun roads between origin and destination"""
    try:
        data = request.get_json()
        origin = data.get('origin')
        destination = data.get('destination')
        min_road_length_mi = data.get('min_road_length_mi', 2.0)
        min_speed_kph = data.get('min_speed_kph', 30.0)
        peak_window_mi = data.get('peak_window_mi', 0.5)
        max_detour_mi = data.get('max_detour_mi', 20.0)
        max_fun_roads = data.get('max_fun_roads', 10)
        
        if not origin or not destination:
            return jsonify({'error': 'Origin and destination are required'}), 400
        
        # Try external routing first (no road network required)
        try:
            logger.info("Attempting external routing...")
            trip_data = find_route_with_fun_roads_external(
                origin=origin,
                destination=destination,
                min_road_length_mi=min_road_length_mi,
                min_speed_kph=min_speed_kph,
                peak_window_mi=peak_window_mi,
                max_detour_mi=max_detour_mi,
                max_fun_roads=max_fun_roads
            )
            
            # Generate trip summary
            summary = get_trip_summary_external(trip_data)
            
            return jsonify({
                'route': trip_data['route'],
                'fun_roads': trip_data['fun_roads'],
                'total_distance_mi': trip_data['total_distance_mi'],
                'detour_distance_mi': trip_data['detour_distance_mi'],
                'base_route_distance_mi': trip_data['base_route_distance_mi'],
                'external_routing': trip_data['external_routing'],
                'summary': summary
            })
            
        except Exception as external_error:
            logger.warning(f"External routing failed: {external_error}")
            
            # Fallback to OSMnx routing if road network is loaded
            if road_data['G'] is None or road_data['edges'] is None:
                return jsonify({'error': 'No road network loaded and external routing failed. Please load a road network first or check your API configuration.'}), 400
            
            logger.info("Falling back to OSMnx routing...")
            G = road_data['G']
            
            # Find route with fun roads using OSMnx
            trip_data = find_route_with_fun_roads(
                G=G,
                origin=origin,
                destination=destination,
                min_road_length_mi=min_road_length_mi,
                min_speed_kph=min_speed_kph,
                peak_window_mi=peak_window_mi,
                max_detour_mi=max_detour_mi,
                max_fun_roads=max_fun_roads
            )
            
            # Generate trip summary
            summary = get_trip_summary(trip_data)
            
            return jsonify({
                'route': trip_data['route'],
                'fun_roads': trip_data['fun_roads'],
                'total_distance_mi': trip_data['total_distance_mi'],
                'detour_distance_mi': trip_data['detour_distance_mi'],
                'base_route_distance_mi': trip_data['base_route_distance_mi'],
                'external_routing': trip_data.get('external_routing', False),
                'summary': summary
            })
        
    except Exception as e:
        logger.error(f"Error planning trip: {e}")
        return jsonify({'error': str(e)}), 500

if __name__ == '__main__':
    debug = os.environ.get("SERPE_FLASK_DEBUG", "1") == "1"
    use_reloader = os.environ.get("FLASK_USE_RELOADER", "0") == "1"
    app.run(debug=debug, port=5050, use_reloader=use_reloader)
