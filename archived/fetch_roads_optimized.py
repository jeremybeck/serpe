# ========== fetch_roads_optimized.py ==========
"""
Optimized module: fetch_roads_optimized
Functions to load and extract ordered road geometry from OSMnx graphs with performance optimizations.
"""
import osmnx as ox
import networkx as nx
from shapely.ops import unary_union
from shapely.geometry import LineString, Point
from itertools import chain
import pandas as pd
import geopandas as gpd
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
import logging
import numpy as np
from typing import Optional

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def get_graph_optimized(place: str, dist_m: float = 40000, simplify: bool = True, 
                       custom_filter: Optional[str] = None) -> nx.MultiDiGraph:
    """
    Optimized graph loading with configurable filters and simplification.
    
    Args:
        place: Place name or address
        dist_m: Distance in meters
        simplify: Whether to simplify the graph topology
        custom_filter: Custom OSM filter string for road types
    """
    try:
        # Use custom filter to focus on interesting road types
        if custom_filter is None:
            custom_filter = '["highway"~"motorway|trunk|primary|secondary|tertiary|residential|unclassified|service"]'
        
        logger.info(f"Loading graph for {place} with distance {dist_m}m")
        start_time = time.time()
        
        # Try address-based loading first
        try:
            G = ox.graph_from_address(
                place, 
                dist=dist_m, 
                dist_type='bbox', 
                network_type='drive',
                custom_filter=custom_filter,
                simplify=simplify,
                truncate_by_edge=True
            )
        except Exception:
            # Fallback to polygon-based loading
            gdf = ox.geocode_to_gdf(place)
            if gdf.empty:
                raise ValueError(f"Could not geocode '{place}'")
            poly = gdf.geometry.iloc[0].buffer(dist_m)
            G = ox.graph_from_polygon(
                poly, 
                network_type='drive',
                custom_filter=custom_filter,
                simplify=simplify,
                truncate_by_edge=True
            )
        
        # Project to consistent CRS
        G = ox.project_graph(G, to_crs='epsg:4326')
        
        load_time = time.time() - start_time
        logger.info(f"Graph loaded in {load_time:.2f}s with {len(G.nodes)} nodes and {len(G.edges)} edges")
        
        return G
        
    except Exception as e:
        logger.error(f"Error loading graph: {e}")
        raise


def get_named_edges_optimized(G: nx.MultiDiGraph, min_length_m: float = 100):
    """
    Get named edges with additional filtering for performance.
    
    Args:
        G: OSMnx graph
        min_length_m: Minimum edge length in meters to include
    """
    edges = ox.graph_to_gdfs(G, nodes=False)
    
    # Filter out edges without geometry
    edges = edges[edges.geometry.notnull()]
    
    # Filter by minimum length
    edges = edges[edges['length'] >= min_length_m]
    
    # Filter for named roads only
    edges = edges[(edges['name'].notna()) | (edges['ref'].notna())]
    
    # Add speed data if not present
    if 'speed_kph' not in edges.columns:
        edges = ox.add_edge_speeds(G, edges)
    
    logger.info(f"Filtered to {len(edges)} named edges")
    return edges


def extract_road_geometry_optimized(G: nx.MultiDiGraph, edges, road_name: str, 
                                   max_segments: int = 50):
    """
    Optimized road geometry extraction with early termination.
    
    Args:
        G: OSMnx graph
        edges: GeoDataFrame of edges
        road_name: Name of the road to extract
        max_segments: Maximum number of segments to process
    """
    # Filter edges with matching name or ref
    def match(val):
        if isinstance(val, list):
            return road_name in val
        return val == road_name
    
    subset = edges[edges['name'].apply(match) | edges['ref'].apply(match)]
    
    if subset.empty:
        return None
    
    # Early termination for very large roads
    if len(subset) > max_segments:
        logger.warning(f"Road {road_name} has {len(subset)} segments, truncating to {max_segments}")
        subset = subset.head(max_segments)
    
    # Build subgraph of nodes
    node_pairs = [(u, v) for u, v, _ in subset.index]
    nodes = set(chain.from_iterable(node_pairs))
    sub = G.subgraph(nodes)
    
    # Find longest simple path by node count
    best_path, best_len = [], 0
    
    # Limit path finding for performance
    max_paths_to_check = min(100, len(nodes) * 2)
    paths_checked = 0
    
    for u in nodes:
        if paths_checked >= max_paths_to_check:
            break
        for v in nodes:
            if paths_checked >= max_paths_to_check:
                break
            if u != v and nx.has_path(sub, u, v):
                try:
                    path = nx.shortest_path(sub, u, v, weight='length')
                    if len(path) > best_len:
                        best_len, best_path = len(path), path
                    paths_checked += 1
                except nx.NetworkXNoPath:
                    continue
    
    if best_path:
        # Stitch geometries in order
        coords = []
        for u, v in zip(best_path[:-1], best_path[1:]):
            data = G[u][v][0]
            geom = data.get('geometry') or LineString([
                (G.nodes[u]['x'], G.nodes[u]['y']),
                (G.nodes[v]['x'], G.nodes[v]['y'])
            ])
            coords.extend(list(geom.coords))
        return LineString(coords)
    
    # Fallback: dissolve all segments
    merged = unary_union(subset.geometry.values)
    return merged


def discover_top_roads_optimized(G, edges: gpd.GeoDataFrame, min_len_mi: float,
                                min_speed_kph: float, peak_window_mi: float,
                                max_roads: int = 100, batch_size: int = 10) -> pd.DataFrame:
    """
    Optimized batch discovery with parallel processing and early filtering.
    
    Args:
        G: OSMnx graph
        edges: GeoDataFrame of edges
        min_len_mi: minimum total road length in miles
        min_speed_kph: minimum average speed (kph)
        peak_window_mi: window size in miles for peak FD
        max_roads: maximum number of roads to process
        batch_size: number of roads to process in parallel
    """
    from fractal import resample, sliding_fd, fractal_dim
    
    # Explode names into a flat list
    ed = edges.explode('name').rename(columns={'name':'road_name'})
    ed = ed[ed['road_name'].notna()].copy()
    
    # Pre-filter by basic criteria
    road_metrics = []
    for name in ed['road_name'].unique():
        subset = ed[ed['road_name'] == name]
        length_m = subset['length'].sum()
        length_mi = length_m * 0.000621371
        if length_m == 0:
            continue
        avg_speed = (subset['speed_kph'] * subset['length']).sum() / length_m
        
        # Early filtering
        if length_mi >= min_len_mi and avg_speed >= min_speed_kph:
            road_metrics.append({
                'road_name': name,
                'length_mi': length_mi,
                'avg_speed_kph': avg_speed,
                'segment_count': len(subset)
            })
    
    # Sort by length and speed to prioritize interesting roads
    road_metrics.sort(key=lambda x: (x['length_mi'], x['avg_speed_kph']), reverse=True)
    
    # Limit to top candidates
    road_metrics = road_metrics[:max_roads]
    
    logger.info(f"Processing {len(road_metrics)} roads out of {len(ed['road_name'].unique())} candidates")
    
    results = []
    
    def process_road_batch(road_batch):
        batch_results = []
        for road_info in road_batch:
            name = road_info['road_name']
            
            try:
                # Extract geometry
                geom = extract_road_geometry_optimized(G, edges, name)
                if geom is None:
                    continue
                
                # Compute FD on projected coords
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
                win_pts = max(2, int(peak_window_mi * 1609 / 10))
                fds, _ = sliding_fd(xs, ys, win_pts)
                fd_pk = max(fds) if fds else fd_ovr
                
                batch_results.append({
                    'road_name': name,
                    'length_mi': road_info['length_mi'],
                    'avg_speed_kph': road_info['avg_speed_kph'],
                    'fd_overall': fd_ovr,
                    'fd_peak': fd_pk,
                    'geometry': geom
                })
                
            except Exception as e:
                logger.warning(f"Error processing road {name}: {e}")
                continue
        
        return batch_results
    
    # Process in batches for better performance
    for i in range(0, len(road_metrics), batch_size):
        batch = road_metrics[i:i + batch_size]
        batch_results = process_road_batch(batch)
        results.extend(batch_results)
        
        logger.info(f"Processed batch {i//batch_size + 1}/{(len(road_metrics) + batch_size - 1)//batch_size}")
    
    # Build GeoDataFrame
    if not results:
        return pd.DataFrame(results)
    
    roads = pd.DataFrame(results)
    roads = gpd.GeoDataFrame(roads, geometry='geometry', crs='EPSG:4326')
    
    # Sort by peak twistiness
    roads = roads.sort_values(['fd_peak', 'fd_overall'], ascending=False)
    
    logger.info(f"Discovered {len(roads)} twisty roads")
    return roads


def get_graph_with_caching(place: str, cache_file: Optional[str] = None, **kwargs):
    """
    Load graph with optional caching to avoid repeated downloads.
    
    Args:
        place: Place name
        cache_file: Optional cache file path
        **kwargs: Additional arguments for get_graph_optimized
    """
    import pickle
    import os
    
    if cache_file and os.path.exists(cache_file):
        try:
            logger.info(f"Loading cached graph from {cache_file}")
            with open(cache_file, 'rb') as f:
                return pickle.load(f)
        except Exception as e:
            logger.warning(f"Failed to load cache: {e}")
    
    G = get_graph_optimized(place, **kwargs)
    
    if cache_file:
        try:
            logger.info(f"Caching graph to {cache_file}")
            with open(cache_file, 'wb') as f:
                pickle.dump(G, f)
        except Exception as e:
            logger.warning(f"Failed to cache graph: {e}")
    
    return G 