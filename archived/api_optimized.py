# ========== api_optimized.py ==========
"""
Optimized API with performance improvements for OSMnx road fetching.
"""
from flask import Flask, request, jsonify
from flask_cors import CORS
import osmnx as ox
import folium
import numpy as np
import matplotlib.cm as cm
import matplotlib.colors as mcolors
from pyproj import Transformer
import json
from shapely.geometry import LineString, Point
import time
import logging
import os
import pickle
import pandas as pd
import geopandas as gpd
from typing import Optional, Dict, Any

from fetch_roads import get_graph, get_named_edges, extract_road_geometry
from fractal import resample, sliding_fd, fractal_dim
from discover import discover_top_roads

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = Flask(__name__)
CORS(app)

# Global state with caching
road_data = {
    'G': None,
    'edges': None,
    'last_place': None,
    'cache_dir': 'cache'
}

# Ensure cache directory exists
os.makedirs(road_data['cache_dir'], exist_ok=True)


def get_cache_path(place: str) -> str:
    """Generate cache file path for a place"""
    import hashlib
    place_hash = hashlib.md5(place.encode()).hexdigest()
    return os.path.join(road_data['cache_dir'], f"{place_hash}.pkl")


def load_graph_with_cache(place: str, dist_m: float = 40000) -> Optional[Any]:
    """Load graph with caching to avoid repeated downloads"""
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
    
    # Load fresh data
    try:
        logger.info(f"Loading fresh graph for {place}")
        start_time = time.time()
        
        G = get_graph(place, dist_m)
        if G is None:
            return None
        
        # Add speed data
        G = ox.add_edge_speeds(G)
        G = ox.add_edge_travel_times(G)
        
        load_time = time.time() - start_time
        logger.info(f"Graph loaded in {load_time:.2f}s")
        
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


def get_filtered_edges(G, min_length_m: float = 100):
    """Get named edges with additional filtering for performance"""
    edges = get_named_edges(G)
    
    # Filter by minimum length
    edges = edges[edges['length'] >= min_length_m]
    
    # Simple filtering: keep roads with at least 2 segments
    road_counts = edges['name'].value_counts()
    roads_with_multiple_segments = road_counts[road_counts >= 2].index
    edges = edges[edges['name'].isin(roads_with_multiple_segments)]
    
    logger.info(f"Filtered to {len(edges)} edges from {len(roads_with_multiple_segments)} roads")
    return edges


def discover_roads_optimized(G, edges, min_len: float, min_speed: float, 
                           peak_window: float, max_roads: int = 50) -> list:
    """
    Optimized road discovery with early filtering and limits
    """
    logger.info(f"Starting optimized discovery with max_roads={max_roads}")
    start_time = time.time()
    
    # Pre-filter roads by basic criteria before expensive FD calculations
    road_candidates = []
    
    # Group by road name and calculate basic metrics
    for name in edges['name'].unique():
        if pd.isna(name):
            continue
            
        road_edges = edges[edges['name'] == name]
        total_length = road_edges['length'].sum()
        length_mi = total_length * 0.000621371
        
        if length_mi < min_len:
            continue
            
        avg_speed = road_edges['speed_kph'].mean()
        if avg_speed < min_speed:
            continue
            
        road_candidates.append({
            'name': name,
            'length_mi': length_mi,
            'avg_speed': avg_speed,
            'segment_count': len(road_edges)
        })
    
    # Sort by length and speed to prioritize interesting roads
    road_candidates.sort(key=lambda x: (x['length_mi'], x['avg_speed']), reverse=True)
    
    # Limit to top candidates
    road_candidates = road_candidates[:max_roads]
    
    logger.info(f"Found {len(road_candidates)} candidates, processing top {len(road_candidates)}")
    
    # Process candidates with full FD calculation
    results = []
    for i, candidate in enumerate(road_candidates):
        try:
            name = candidate['name']
            
            # Extract geometry
            geom = extract_road_geometry(G, edges, name)
            if geom is None:
                continue
            
            # Calculate fractal dimensions
            if hasattr(geom, 'geoms'):
                coords_ll = []
                for part in geom.geoms:
                    coords_ll.extend(list(part.coords))
            else:
                coords_ll = list(geom.coords)
            
            # Transform to WebMercator for metric calculations
            transformer = gpd.GeoSeries([geom], crs='EPSG:4326').to_crs('EPSG:3857').geometry.iloc[0]
            coords_m = list(transformer.coords)
            
            # Resample
            pts = resample(coords_m, spacing_m=10)
            xs = np.array([p[0] for p in pts])
            ys = np.array([p[1] for p in pts])
            fd_ovr = fractal_dim(xs, ys)
            
            # Peak FD
            win_pts = max(2, int(peak_window * 1609 / 10))
            fds, _ = sliding_fd(xs, ys, win_pts)
            fd_pk = max(fds) if fds else fd_ovr
            
            results.append({
                'road_name': name,
                'length_mi': candidate['length_mi'],
                'avg_speed_kph': candidate['avg_speed'],
                'fd_overall': fd_ovr,
                'fd_peak': fd_pk
            })
            
            if (i + 1) % 10 == 0:
                logger.info(f"Processed {i + 1}/{len(road_candidates)} roads")
                
        except Exception as e:
            logger.warning(f"Error processing road {candidate['name']}: {e}")
            continue
    
    # Sort by peak twistiness
    results.sort(key=lambda x: (x['fd_peak'], x['fd_overall']), reverse=True)
    
    discovery_time = time.time() - start_time
    logger.info(f"Discovery completed in {discovery_time:.2f}s, found {len(results)} roads")
    
    return results


@app.route('/api/load-roads', methods=['POST'])
def load_roads():
    """Load road network for a given place with caching"""
    data = request.get_json()
    place = data.get('place', 'Golden, CO, USA')
    dist_m = data.get('dist_m', 40000)
    
    try:
        G = load_graph_with_cache(place, dist_m)
        if G is None:
            return jsonify({'error': f"Could not load network for '{place}'"}), 400
        
        # Get filtered edges
        edges = get_filtered_edges(G)
        
        road_data['G'] = G
        road_data['edges'] = edges
        road_data['last_place'] = place
        
        return jsonify({
            'success': True,
            'message': 'Road network loaded successfully',
            'place': place,
            'node_count': len(G.nodes),
            'edge_count': len(G.edges),
            'named_roads': len(edges['name'].unique())
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/road-names', methods=['GET'])
def get_road_names():
    """Get list of available road names"""
    if road_data['edges'] is None:
        return jsonify({'error': 'No road network loaded'}), 400
    
    edges = road_data['edges']
    names = edges['name'].dropna().unique().tolist()
    
    return jsonify({'road_names': sorted(names)})


@app.route('/api/discover-roads', methods=['POST'])
def discover_roads():
    """Discover top twisty roads with optimized processing"""
    if road_data['G'] is None or road_data['edges'] is None:
        return jsonify({'error': 'No road network loaded'}), 400
    
    data = request.get_json()
    min_len = data.get('min_len', 5.0)
    min_speed = data.get('min_speed', 20.0)
    peak_window = data.get('peak_window', 1.0)
    max_roads = data.get('max_roads', 50)  # Limit for performance
    
    try:
        roads = discover_roads_optimized(
            road_data['G'],
            edges=road_data['edges'],
            min_len=min_len,
            min_speed=min_speed * 1.60934,  # Convert to kph
            peak_window=peak_window,
            max_roads=max_roads
        )
        
        return jsonify({'roads': roads})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/road-details', methods=['POST'])
def get_road_details():
    """Get detailed information and geometry for a specific road"""
    if road_data['G'] is None or road_data['edges'] is None:
        return jsonify({'error': 'No road network loaded'}), 400
    
    data = request.get_json()
    road_name = data.get('road_name')
    
    if not road_name:
        return jsonify({'error': 'Road name is required'}), 400
    
    try:
        edges = road_data['edges']
        G = road_data['G']
        
        # Extract geometry
        geom = extract_road_geometry(G, edges, road_name)
        if geom is None:
            return jsonify({'error': 'No geometry found for this road'}), 404
        
        # Get coordinates
        coords = []
        if hasattr(geom, 'geoms'):
            for part in geom.geoms:
                coords.extend(list(part.coords))
        else:
            coords.extend(list(geom.coords))
        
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
        
        # Calculate sliding window FD for heatmap
        window_len = 100
        fds, segs = sliding_fd(xs, ys, window_len)
        
        # Convert segments back to lat/lon for display
        transform_to_ll = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True)
        heatmap_data = []
        
        if fds:
            norm = mcolors.Normalize(vmin=min(fds), vmax=max(fds))
            cmap = cm.plasma
            
            for seg, fd in zip(segs, fds):
                seg_ll = [transform_to_ll.transform(x, y) for x, y in seg]
                color = mcolors.to_hex(cmap(norm(fd)))
                heatmap_data.append({
                    'coordinates': [(lat, lon) for lon, lat in seg_ll],
                    'fd': float(fd),
                    'color': color
                })
        
        return jsonify({
            'road_name': road_name,
            'metrics': {
                'length_mi': float(length_mi),
                'avg_speed_mph': float(avg_mph),
                'drive_time_min': float(time_min),
                'fd_overall': float(fd_overall)
            },
            'geometry': {
                'coordinates': coords,
                'center': [float(np.mean([pt[1] for pt in coords])), float(np.mean([pt[0] for pt in coords]))]
            },
            'heatmap': heatmap_data
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/status', methods=['GET'])
def get_status():
    """Get current application status"""
    return jsonify({
        'loaded': road_data['G'] is not None,
        'last_place': road_data['last_place'],
        'cache_dir': road_data['cache_dir']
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


if __name__ == '__main__':
    app.run(debug=True, port=5050) 