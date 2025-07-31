# ========== optimization_utils.py ==========
"""
Simple optimization utilities for OSMnx road fetching.
These functions can be easily integrated into your existing codebase.
"""
import os
import pickle
import hashlib
import time
import logging
import pandas as pd
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)


def get_cache_path(place: str, cache_dir: str = "cache") -> str:
    """Generate cache file path for a place"""
    place_hash = hashlib.md5(place.encode()).hexdigest()
    return os.path.join(cache_dir, f"{place_hash}.pkl")


def load_graph_with_cache(place: str, get_graph_func, dist_m: float = 40000, 
                         cache_dir: str = "cache") -> Optional[Any]:
    """
    Load graph with caching to avoid repeated downloads.
    
    Args:
        place: Place name
        get_graph_func: Function to load graph (e.g., get_graph from fetch_roads)
        dist_m: Distance in meters
        cache_dir: Cache directory path
    
    Returns:
        OSMnx graph or None if loading failed
    """
    # Ensure cache directory exists
    os.makedirs(cache_dir, exist_ok=True)
    
    cache_path = get_cache_path(place, cache_dir)
    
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
        
        G = get_graph_func(place, dist_m)
        if G is None:
            return None
        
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


def get_adaptive_parameters(place: str) -> Dict[str, Any]:
    """
    Get adaptive parameters based on place characteristics.
    
    Args:
        place: Place name
    
    Returns:
        Dictionary of optimized parameters
    """
    place_lower = place.lower()
    
    # Urban areas: smaller distance, higher resolution
    if any(keyword in place_lower for keyword in ['city', 'urban', 'downtown', 'metro']):
        return {
            'dist_m': 25000,
            'min_length_m': 200,
            'max_roads': 30,
            'batch_size': 5
        }
    
    # Rural areas: larger distance, lower resolution
    elif any(keyword in place_lower for keyword in ['rural', 'country', 'mountain', 'forest']):
        return {
            'dist_m': 60000,
            'min_length_m': 50,
            'max_roads': 80,
            'batch_size': 15
        }
    
    # Default parameters
    return {
        'dist_m': 40000,
        'min_length_m': 100,
        'max_roads': 50,
        'batch_size': 10
    }


def pre_filter_roads(edges, min_len: float, min_speed: float, max_roads: int = 50):
    """
    Pre-filter roads by basic criteria before expensive FD calculations.
    
    Args:
        edges: GeoDataFrame of road edges
        min_len: Minimum length in miles
        min_speed: Minimum speed in kph
        max_roads: Maximum number of roads to return
    
    Returns:
        List of road candidates with basic metrics
    """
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
    return road_candidates[:max_roads]


def process_roads_with_progress(road_candidates, process_func, batch_size: int = 10):
    """
    Process roads in batches with progress tracking.
    
    Args:
        road_candidates: List of road candidates
        process_func: Function to process each road
        batch_size: Number of roads to process per batch
    
    Returns:
        List of processed results
    """
    results = []
    total_batches = (len(road_candidates) + batch_size - 1) // batch_size
    
    for i in range(0, len(road_candidates), batch_size):
        batch = road_candidates[i:i + batch_size]
        
        # Process batch
        batch_results = []
        for candidate in batch:
            try:
                result = process_func(candidate)
                if result:
                    batch_results.append(result)
            except Exception as e:
                logger.warning(f"Error processing road {candidate['name']}: {e}")
                continue
        
        results.extend(batch_results)
        
        # Log progress
        batch_num = i // batch_size + 1
        logger.info(f"Processed batch {batch_num}/{total_batches} ({len(batch_results)} roads)")
    
    return results


def clear_cache(cache_dir: str = "cache"):
    """Clear the graph cache"""
    try:
        if os.path.exists(cache_dir):
            cache_files = [f for f in os.listdir(cache_dir) if f.endswith('.pkl')]
            for file in cache_files:
                os.remove(os.path.join(cache_dir, file))
            logger.info(f"Cleared {len(cache_files)} cached files")
            return len(cache_files)
        return 0
    except Exception as e:
        logger.error(f"Error clearing cache: {e}")
        return 0


def measure_performance(func):
    """Decorator to measure function performance"""
    def wrapper(*args, **kwargs):
        start_time = time.time()
        result = func(*args, **kwargs)
        end_time = time.time()
        
        logger.info(f"{func.__name__} took {end_time - start_time:.2f} seconds")
        return result
    return wrapper


# Configuration presets for different area types
URBAN_CONFIG = {
    'dist_m': 25000,
    'min_length_m': 200,
    'max_roads': 30,
    'batch_size': 5
}

RURAL_CONFIG = {
    'dist_m': 60000,
    'min_length_m': 50,
    'max_roads': 80,
    'batch_size': 15
}

MOUNTAIN_CONFIG = {
    'dist_m': 80000,
    'min_length_m': 25,
    'max_roads': 100,
    'batch_size': 20
} 