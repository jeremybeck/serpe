"""
Enhanced Trip Planner using external routing services.
This version doesn't require a pre-loaded road network.
"""
import numpy as np
import pandas as pd
import logging
from typing import List, Dict, Tuple, Optional
from shapely.geometry import LineString, Point
import sys
import os
import osmnx as ox
from shapely.ops import transform
import pyproj
from functools import partial

# Add the backend directory to the path
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))

from .routing_service import routing_service
from .discover import discover_top_roads

logger = logging.getLogger(__name__)

def find_route_with_fun_roads_external(origin: str, destination: str, 
                                      min_road_length_mi: float = 2.0,
                                      min_speed_kph: float = 30.0,
                                      peak_window_mi: float = 0.5,
                                      max_detour_mi: float = 20.0,
                                      max_fun_roads: int = 10) -> Dict:
    """
    Find a route from origin to destination using external routing service.
    This version doesn't require a pre-loaded road network.
    
    Args:
        origin: Origin address
        destination: Destination address
        min_road_length_mi: Minimum length for fun roads (miles)
        min_speed_kph: Minimum speed for fun roads (km/h)
        peak_window_mi: Window size for peak curvature analysis (miles)
        max_detour_mi: Maximum detour distance to include fun roads (miles)
        max_fun_roads: Maximum number of fun roads to include
    
    Returns:
        Dictionary containing route information and fun roads found
    """
    try:
        logger.info(f"Finding route from {origin} to {destination} using external routing")
        
        # Get route using external routing service
        route_data = routing_service.get_route(origin, destination, "driving-car")
        
        if not route_data:
            raise ValueError("Could not find route between origin and destination")
        
        # Extract route information
        route_coordinates = route_data['route_coordinates']
        distance_meters = route_data['distance_meters']
        duration_seconds = route_data['duration_seconds']
        
        # Convert to miles
        distance_miles = distance_meters / 1609.34
        
        logger.info(f"Route found: {distance_miles:.2f} miles, {duration_seconds/60:.1f} minutes")
        
        # Create buffer around the route and find fun roads
        logger.info(f"Starting fun road discovery with parameters: max_detour={max_detour_mi}mi, min_length={min_road_length_mi}mi, min_speed={min_speed_kph}kph")
        fun_roads = find_fun_roads_along_route(
            route_coordinates=route_coordinates,
            max_detour_mi=max_detour_mi,
            min_road_length_mi=min_road_length_mi,
            min_speed_kph=min_speed_kph,
            peak_window_mi=peak_window_mi,
            max_fun_roads=max_fun_roads
        )
        logger.info(f"Fun road discovery completed. Found {len(fun_roads)} fun roads.")
        
        # Calculate total distance including detours
        total_distance = distance_miles
        detour_distance = 0
        if fun_roads:
            # Estimate detour distance (simplified - could be more sophisticated)
            detour_distance = sum(road.get('distance_to_route', 0) for road in fun_roads)
            total_distance += detour_distance
        
        return {
            'route': {
                'distance_mi': distance_miles,
                'duration_min': duration_seconds / 60,
                'coordinates': route_coordinates,
                'instructions': [
                    f"Start at {origin}",
                    f"Follow the route for {distance_miles:.1f} miles",
                    f"End at {destination}"
                ]
            },
            'fun_roads': fun_roads,
            'total_distance_mi': total_distance,
            'detour_distance_mi': detour_distance,
            'base_route_distance_mi': distance_miles,
            'external_routing': True
        }
        
    except Exception as e:
        logger.error(f"Error in external trip planning: {e}")
        raise

def find_fun_roads_along_route(route_coordinates: List[List[float]], 
                              max_detour_mi: float = 20.0,
                              min_road_length_mi: float = 2.0,
                              min_speed_kph: float = 30.0,
                              peak_window_mi: float = 0.5,
                              max_fun_roads: int = 10) -> List[Dict]:
    """
    Find fun roads within a buffer around the route.
    
    Args:
        route_coordinates: List of [lon, lat] coordinates for the route
        max_detour_mi: Maximum detour distance in miles
        min_road_length_mi: Minimum road length in miles
        min_speed_kph: Minimum speed in km/h
        peak_window_mi: Peak curvature window in miles
        max_fun_roads: Maximum number of fun roads to return
        
    Returns:
        List of fun roads with distance to route information
    """
    try:
        logger.info(f"Finding fun roads along route with {len(route_coordinates)} coordinates")
        
        # Create buffer around the route
        route_line = LineString(route_coordinates)
        buffer_distance_degrees = max_detour_mi / 69.0  # Convert miles to degrees
        buffer_polygon = route_line.buffer(buffer_distance_degrees)
        
        # Get bounding box for OSMnx graph download
        minx, miny, maxx, maxy = buffer_polygon.bounds
        
        # Calculate center point for graph download
        center_lat = (miny + maxy) / 2
        center_lon = (minx + maxx) / 2
        
        # Calculate distance for graph download (make it larger than buffer)
        dist_m = max_detour_mi * 1609.34 * 1.5  # Convert to meters with 50% buffer
        
        logger.info(f"Loading OSMnx graph for area around route (center: {center_lat:.4f}, {center_lon:.4f}, distance: {dist_m/1000:.1f}km)")
        
        # Load OSMnx graph for the buffer area
        G = ox.graph_from_point((center_lat, center_lon), dist=dist_m, network_type='drive')
        
        if G is None or len(G.nodes) == 0:
            logger.warning("No graph loaded for route buffer area")
            return []
        
        logger.info(f"Loaded graph with {len(G.nodes)} nodes and {len(G.edges)} edges")
        
        # Add speed data to the graph (using fallback method)
        try:
            # Try to use OSMnx speed module if available
            if hasattr(ox, 'speed'):
                G = ox.speed.add_edge_speeds(G)
                G = ox.speed.add_edge_travel_times(G)
                logger.info("Successfully added speed data using OSMnx speed module")
            else:
                raise AttributeError("OSMnx speed module not available")
        except (AttributeError, Exception) as e:
            logger.warning(f"OSMnx speed module failed: {e}. Using fallback speed assignment.")
            # Fallback: manually add speed data
            for u, v, k, data in G.edges(data=True, keys=True):
                # Default speed based on road type
                if 'highway' in data:
                    if data['highway'] in ['motorway', 'trunk']:
                        data['speed_kph'] = 80
                    elif data['highway'] in ['primary', 'secondary']:
                        data['speed_kph'] = 60
                    elif data['highway'] in ['tertiary', 'residential']:
                        data['speed_kph'] = 40
                    else:
                        data['speed_kph'] = 50
                else:
                    data['speed_kph'] = 50
        
        # Ensure all edges have valid speed data
        for u, v, k, data in G.edges(data=True, keys=True):
            if 'speed_kph' not in data or (isinstance(data['speed_kph'], float) and np.isnan(data['speed_kph'])):
                # Default speed based on road type
                if 'highway' in data:
                    if data['highway'] in ['motorway', 'trunk']:
                        data['speed_kph'] = 80
                    elif data['highway'] in ['primary', 'secondary']:
                        data['speed_kph'] = 60
                    elif data['highway'] in ['tertiary', 'residential']:
                        data['speed_kph'] = 40
                    else:
                        data['speed_kph'] = 50
                else:
                    data['speed_kph'] = 50
        
        # Get edges and filter for named roads
        edges = ox.graph_to_gdfs(G, nodes=False, edges=True)
        
        # Filter for named roads with minimum length
        named_edges = edges[edges['name'].notna()]
        min_length_m = min_road_length_mi * 1609.34
        named_edges = named_edges[named_edges['length'] >= min_length_m]
        
        if len(named_edges) == 0:
            logger.warning("No named roads found in buffer area")
            return []
        
        logger.info(f"Found {len(named_edges)} named roads in buffer area")
        
        # Find fun roads using existing discovery logic
        fun_roads_gdf = discover_top_roads(
            G=G,
            edges=named_edges,
            min_len_mi=min_road_length_mi,
            min_speed_kph=min_speed_kph,
            peak_window_mi=peak_window_mi
        )
        
        if len(fun_roads_gdf) == 0:
            logger.info("No fun roads found in buffer area")
            return []
        
        logger.info(f"Found {len(fun_roads_gdf)} fun roads in buffer area")
        
        # Calculate distance from route for each fun road
        fun_roads_with_distance = []
        for idx, road in fun_roads_gdf.iterrows():
            try:
                # Get road geometry
                road_geom = road['geometry']
                
                # Calculate minimum distance from route to this road
                distance_to_route = route_line.distance(road_geom) * 69.0  # Convert to miles
                
                # Only include roads within max detour distance
                if distance_to_route <= max_detour_mi:
                    # Convert geometry to coordinates
                    if hasattr(road_geom, 'coords'):
                        coords = list(road_geom.coords)
                    elif hasattr(road_geom, 'geoms'):
                        coords = []
                        for part in road_geom.geoms:
                            coords.extend(list(part.coords))
                    else:
                        coords = []
                    
                    # Handle NaN values in speed data
                    avg_speed = road.get('avg_speed_kph', 50)
                    if isinstance(avg_speed, float) and np.isnan(avg_speed):
                        avg_speed = 50  # Default speed if NaN
                    
                    fun_road = {
                        'road_name': road['road_name'],
                        'length_mi': float(road['length_mi']),
                        'fd_overall': float(road['fd_overall']),
                        'fd_peak': float(road.get('fd_peak', 0)),
                        'total_curvature': float(road.get('total_curvature', 0)),
                        'peak_curvature_density': float(road.get('peak_curvature_density', 0)),
                        'avg_speed_kph': float(avg_speed),
                        'distance_to_route': distance_to_route,
                        'coordinates': coords,
                        'surface': road.get('surface', None)
                    }
                    fun_roads_with_distance.append(fun_road)
                    
            except Exception as e:
                logger.warning(f"Error processing road {road.get('road_name', 'unknown')}: {e}")
                continue
        
        # Sort by curvature-first fun factor and limit results.
        fun_roads_with_distance.sort(
            key=lambda x: (
                x.get('peak_curvature_density', 0),
                x.get('total_curvature', 0),
                x.get('fd_peak', 0),
                x.get('fd_overall', 0),
            ),
            reverse=True,
        )
        fun_roads_with_distance = fun_roads_with_distance[:max_fun_roads]
        
        logger.info(f"Returning {len(fun_roads_with_distance)} fun roads along route")
        return fun_roads_with_distance
        
    except Exception as e:
        logger.error(f"Error finding fun roads along route: {e}")
        return []

def get_trip_summary_external(route_data: Dict) -> Dict:
    """
    Generate a summary of the trip with key statistics.
    """
    route = route_data.get('route', {})
    fun_roads = route_data.get('fun_roads', [])
    
    if not fun_roads:
        return {
            'total_distance_mi': route.get('distance_mi', 0),
            'duration_min': route.get('duration_min', 0),
            'fun_roads_count': 0,
            'avg_fun_factor': 0,
            'detour_percentage': 0,
            'summary': "Direct route - external routing used",
            'external_routing': True
        }
    
    # Calculate statistics (for when fun roads are implemented)
    avg_fun_factor = np.mean([road['fd_overall'] for road in fun_roads])
    detour_percentage = (route_data['detour_distance_mi'] / route_data['base_route_distance_mi']) * 100
    
    # Generate summary
    if detour_percentage < 10:
        summary = f"Efficient route with {len(fun_roads)} fun roads nearby"
    elif detour_percentage < 25:
        summary = f"Moderate detour with {len(fun_roads)} exciting roads"
    else:
        summary = f"Adventure route with {len(fun_roads)} scenic detours"
    
    return {
        'total_distance_mi': route_data['total_distance_mi'],
        'duration_min': route.get('duration_min', 0),
        'fun_roads_count': len(fun_roads),
        'avg_fun_factor': avg_fun_factor,
        'detour_percentage': detour_percentage,
        'summary': summary,
        'external_routing': True
    }

def create_route_buffer_for_analysis(route_coordinates: List[List[float]], 
                                   buffer_distance_miles: float = 20.0) -> Optional[Dict]:
    """
    Create a buffer around a route for future OSMnx analysis.
    This is a placeholder for when you want to add fun road discovery.
    
    Args:
        route_coordinates: List of [lon, lat] coordinates
        buffer_distance_miles: Buffer distance in miles
        
    Returns:
        Buffer information for OSMnx analysis
    """
    try:
        # Create LineString from route coordinates
        route_line = LineString(route_coordinates)
        
        # Create buffer (convert miles to degrees approximately)
        buffer_distance_degrees = buffer_distance_miles / 69.0
        buffer_polygon = route_line.buffer(buffer_distance_degrees)
        
        # Get bounding box for OSMnx graph download
        minx, miny, maxx, maxy = buffer_polygon.bounds
        
        return {
            'buffer_polygon': buffer_polygon,
            'bounds': (minx, miny, maxx, maxy),
            'center': route_line.centroid.coords[0],
            'route_length_miles': route_line.length * 69.0,
            'buffer_distance_miles': buffer_distance_miles
        }
        
    except Exception as e:
        logger.error(f"Error creating route buffer: {e}")
        return None
