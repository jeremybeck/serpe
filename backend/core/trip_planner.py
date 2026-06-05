import osmnx as ox
import numpy as np
import pandas as pd
import geopandas as gpd
from shapely.geometry import LineString, Point
from typing import List, Dict, Tuple, Optional
import logging
from .discover import discover_top_roads
from .fetch_roads import get_named_edges

logger = logging.getLogger(__name__)

def find_route_with_fun_roads(G, origin: str, destination: str, 
                             min_road_length_mi: float = 2.0,
                             min_speed_kph: float = 30.0,
                             peak_window_mi: float = 0.5,
                             max_detour_mi: float = 20.0,
                             max_fun_roads: int = 10) -> Dict:
    """
    Find a route from origin to destination that includes fun roads along the way.
    
    Args:
        G: OSMnx graph
        origin: Origin address or coordinates
        destination: Destination address or coordinates
        min_road_length_mi: Minimum length for fun roads (miles)
        min_speed_kph: Minimum speed for fun roads (km/h)
        peak_window_mi: Window size for peak curvature analysis (miles)
        max_detour_mi: Maximum detour distance to include fun roads (miles)
        max_fun_roads: Maximum number of fun roads to include
    
    Returns:
        Dictionary containing route information and fun roads found
    """
    try:
        # Get the base route
        logger.info(f"Finding base route from {origin} to {destination}")
        
        # Geocode origin and destination
        origin_coords = ox.geocoder.geocode(origin)
        dest_coords = ox.geocoder.geocode(destination)
        
        if origin_coords is None or dest_coords is None:
            raise ValueError("Could not geocode origin or destination")
        
        # Find the nearest nodes
        origin_node = ox.nearest_nodes(G, origin_coords[1], origin_coords[0])
        dest_node = ox.nearest_nodes(G, dest_coords[1], dest_coords[0])
        
        # Get the shortest path
        try:
            route_nodes = ox.shortest_path(G, origin_node, dest_node, weight='length')
            if route_nodes is None:
                raise ValueError("No route found between origin and destination")
        except Exception as e:
            logger.warning(f"Could not find shortest path: {e}")
            # Try with different weight
            route_nodes = ox.shortest_path(G, origin_node, dest_node, weight='travel_time')
            if route_nodes is None:
                raise ValueError("No route found between origin and destination")
        
        # Get route geometry
        route_edges = []
        for i in range(len(route_nodes) - 1):
            edge_data = G.get_edge_data(route_nodes[i], route_nodes[i + 1])
            if edge_data:
                # Get the first edge (there might be multiple between same nodes)
                edge_key = list(edge_data.keys())[0]
                route_edges.append((route_nodes[i], route_nodes[i + 1], edge_key))
        
        # Calculate base route distance
        base_route_distance = sum(
            G.get_edge_data(u, v, k).get('length', 0) 
            for u, v, k in route_edges
        ) / 1609.34  # Convert to miles
        
        logger.info(f"Base route distance: {base_route_distance:.2f} miles")
        
        # Get all named edges for fun road discovery
        edges = get_named_edges(G)
        
        # Discover fun roads in the area
        logger.info("Discovering fun roads in the area")
        # Ensure edges is a GeoDataFrame
        if not isinstance(edges, gpd.GeoDataFrame):
            logger.warning("Edges is not a GeoDataFrame, converting...")
            edges = gpd.GeoDataFrame(edges, crs='EPSG:4326')
        
        fun_roads_gdf = discover_top_roads(
            G=G,
            edges=edges,
            min_len_mi=min_road_length_mi,
            min_speed_kph=min_speed_kph,
            peak_window_mi=peak_window_mi
        )
        
        if len(fun_roads_gdf) == 0:
            logger.warning("No fun roads found in the area")
            return {
                'route': {
                    'distance_mi': base_route_distance,
                    'coordinates': [],
                    'instructions': []
                },
                'fun_roads': [],
                'total_distance_mi': base_route_distance,
                'detour_distance_mi': 0
            }
        
        # Find fun roads that are reasonably close to the route
        route_line = LineString([
            (G.nodes[node]['x'], G.nodes[node]['y']) 
            for node in route_nodes
        ])
        
        nearby_fun_roads = []
        for idx, road in fun_roads_gdf.iterrows():
            road_geom = road['geometry']
            # Check if geometry is a Shapely geometry object with distance method
            if hasattr(road_geom, 'distance') and hasattr(road_geom, 'coords'):
                try:
                    distance_to_route = road_geom.distance(route_line) * 69  # Convert to miles
                    if distance_to_route <= max_detour_mi:
                        nearby_fun_roads.append({
                            'road': road,
                            'distance_to_route': distance_to_route,
                            'index': idx
                        })
                except Exception as e:
                    logger.warning(f"Error calculating distance for road {road['road_name']}: {e}")
                    continue
        
        # Sort by distance to route and then by curvature-first fun factor.
        nearby_fun_roads.sort(
            key=lambda x: (
                x['distance_to_route'],
                -float(x['road'].get('curvature_peak', x['road'].get('fd_overall', 0)) or 0),
                -float(x['road'].get('curvature_avg', 0) or 0),
            )
        )
        
        # Take the top fun roads
        selected_fun_roads = nearby_fun_roads[:max_fun_roads]
        
        # Create enhanced route with fun roads
        enhanced_route = create_enhanced_route(G, route_nodes, selected_fun_roads, origin_coords, dest_coords)
        
        # Calculate total distance
        total_distance = enhanced_route['distance_mi']
        detour_distance = total_distance - base_route_distance
        
        # Prepare fun roads for response
        fun_roads_response = []
        for item in selected_fun_roads:
            road = item['road']
            geom = road['geometry']
            
            # Extract coordinates
            if hasattr(geom, 'coords'):
                coords = list(geom.coords)
            elif hasattr(geom, 'geoms'):
                coords = []
                for part in geom.geoms:
                    coords.extend(list(part.coords))
            else:
                coords = []
            
            fun_roads_response.append({
                'road_name': road['road_name'],
                'length_mi': float(road['length_mi']),
                'fd_overall': float(road['fd_overall']),
                'fd_peak': float(road['fd_peak']),
                'total_curvature': float(road['total_curvature']),
                'peak_curvature_density': float(road['peak_curvature_density']),
                'coordinates': coords,
                'distance_to_route': item['distance_to_route']
            })
        
        return {
            'route': enhanced_route,
            'fun_roads': fun_roads_response,
            'total_distance_mi': total_distance,
            'detour_distance_mi': detour_distance,
            'base_route_distance_mi': base_route_distance
        }
        
    except Exception as e:
        logger.error(f"Error in trip planning: {e}")
        raise

def create_enhanced_route(G, base_route_nodes: List, fun_roads: List, 
                         origin_coords: Tuple, dest_coords: Tuple) -> Dict:
    """
    Create an enhanced route that includes fun roads as detours.
    """
    # For now, return a simplified route structure
    # In a full implementation, this would create waypoints and optimize the route
    
    route_coords = []
    for node in base_route_nodes:
        route_coords.append([G.nodes[node]['y'], G.nodes[node]['x']])  # lat, lng
    
    # Calculate total distance
    total_distance = 0
    for i in range(len(base_route_nodes) - 1):
        edge_data = G.get_edge_data(base_route_nodes[i], base_route_nodes[i + 1])
        if edge_data:
            edge_key = list(edge_data.keys())[0]
            total_distance += edge_data[edge_key].get('length', 0)
    
    total_distance_mi = total_distance / 1609.34
    
    return {
        'distance_mi': total_distance_mi,
        'coordinates': route_coords,
        'instructions': [
            f"Start at {origin_coords[0]}, {origin_coords[1]}",
            f"Follow the route for {total_distance_mi:.1f} miles",
            f"End at {dest_coords[0]}, {dest_coords[1]}"
        ]
    }

def get_trip_summary(route_data: Dict) -> Dict:
    """
    Generate a summary of the trip with key statistics.
    """
    fun_roads = route_data.get('fun_roads', [])
    
    if not fun_roads:
        return {
            'total_distance_mi': route_data['total_distance_mi'],
            'fun_roads_count': 0,
            'avg_fun_factor': 0,
            'detour_percentage': 0,
            'summary': "Direct route - no fun roads found nearby"
        }
    
    # Calculate statistics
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
        'fun_roads_count': len(fun_roads),
        'avg_fun_factor': avg_fun_factor,
        'detour_percentage': detour_percentage,
        'summary': summary
    }
