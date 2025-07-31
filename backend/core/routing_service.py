"""
External routing service integration for Serpe.
Uses OpenRouteService (or other services) to get routes between points.
"""
import requests
import logging
from typing import List, Dict, Any, Optional, Tuple
from shapely.geometry import LineString
import sys
import os

# Add the backend directory to the path
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))

from utils.secrets import secrets

logger = logging.getLogger(__name__)

class RoutingService:
    """Service for getting routes from external APIs."""
    
    def __init__(self):
        """Initialize the routing service."""
        self.openrouteservice_key = secrets.get_openrouteservice_key()
        self.openrouteservice_url = secrets.get_openrouteservice_url()
        
        if not self.openrouteservice_key:
            logger.warning("OpenRouteService API key not found. External routing will not work.")
    
    def get_route(self, origin: str, destination: str, 
                  profile: str = "driving-car") -> Optional[Dict[str, Any]]:
        """
        Get a route between two points using OpenRouteService.
        
        Args:
            origin: Origin address or coordinates
            destination: Destination address or coordinates
            profile: Routing profile (driving-car, cycling-regular, foot-walking, etc.)
            
        Returns:
            Route data or None if failed
        """
        if not self.openrouteservice_key:
            logger.error("OpenRouteService API key not configured")
            return None
        
        try:
            # First, geocode the addresses to get coordinates
            origin_coords = self._geocode(origin)
            destination_coords = self._geocode(destination)
            
            if not origin_coords or not destination_coords:
                logger.error("Could not geocode origin or destination")
                return None
            
            # Get the route
            route_data = self._get_route_coordinates(origin_coords, destination_coords, profile)
            
            if route_data:
                return {
                    'origin': origin,
                    'destination': destination,
                    'origin_coords': origin_coords,
                    'destination_coords': destination_coords,
                    'route_coordinates': route_data['coordinates'],
                    'distance_meters': route_data['distance'],
                    'duration_seconds': route_data['duration'],
                    'profile': profile
                }
            
        except Exception as e:
            logger.error(f"Error getting route: {e}")
            return None
    
    def _geocode(self, address: str) -> Optional[Tuple[float, float]]:
        """
        Geocode an address to coordinates using OpenRouteService.
        
        Args:
            address: Address to geocode
            
        Returns:
            Tuple of (longitude, latitude) or None if failed
        """
        try:
            # OpenRouteService geocoding endpoint (without /v2)
            url = "https://api.openrouteservice.org/geocode/search"
            headers = {
                'Accept': 'application/json, application/geo+json, application/gpx+xml, img/png; charset=utf-8',
                'Authorization': self.openrouteservice_key,
                'Content-Type': 'application/json; charset=utf-8'
            }
            params = {
                'text': address,
                'size': 1
            }
            
            response = requests.get(url, headers=headers, params=params)
            response.raise_for_status()
            
            data = response.json()
            if data.get('features'):
                coords = data['features'][0]['geometry']['coordinates']
                return tuple(coords)  # (lon, lat)
            
            return None
            
        except Exception as e:
            logger.error(f"Error geocoding {address}: {e}")
            return None
    
    def _get_route_coordinates(self, origin: Tuple[float, float], 
                              destination: Tuple[float, float],
                              profile: str = "driving-car") -> Optional[Dict[str, Any]]:
        """
        Get route coordinates between two points.
        
        Args:
            origin: Origin coordinates (lon, lat)
            destination: Destination coordinates (lon, lat)
            profile: Routing profile
            
        Returns:
            Route data with coordinates, distance, and duration
        """
        try:
            import polyline
        except ImportError:
            polyline = None
        try:
            url = f"{self.openrouteservice_url}/directions/{profile}"
            headers = {
                'Accept': 'application/json, application/geo+json, application/gpx+xml, img/png; charset=utf-8',
                'Authorization': self.openrouteservice_key,
                'Content-Type': 'application/json; charset=utf-8'
            }
            data = {
                'coordinates': [list(origin), list(destination)]
            }
            
            response = requests.post(url, headers=headers, json=data)
            response.raise_for_status()
            
            route_data = response.json()
            
            # OpenRouteService /v2/directions returns 'routes' array
            if route_data.get('routes'):
                route = route_data['routes'][0]
                summary = route['summary']
                # geometry is encoded polyline by default
                geometry = route.get('geometry')
                coordinates = None
                if geometry and polyline:
                    # decode polyline to (lat, lon) pairs, convert to (lon, lat)
                    coords_latlon = polyline.decode(geometry)
                    coordinates = [[lon, lat] for lat, lon in coords_latlon]
                elif geometry and isinstance(geometry, dict) and geometry.get('type') == 'LineString':
                    # fallback: geometry as GeoJSON
                    coordinates = geometry.get('coordinates')
                else:
                    logger.error('No geometry found in route or polyline package missing')
                    return None
                return {
                    'coordinates': coordinates,
                    'distance': summary['distance'],
                    'duration': summary['duration']
                }
            return None
            
        except Exception as e:
            logger.error(f"Error getting route coordinates: {e}")
            return None
    
    def create_route_buffer(self, route_coordinates: List[List[float]], 
                           buffer_distance_miles: float = 20.0) -> LineString:
        """
        Create a buffer around a route for finding nearby roads.
        
        Args:
            route_coordinates: List of [lon, lat] coordinates
            buffer_distance_miles: Buffer distance in miles
            
        Returns:
            LineString geometry of the route
        """
        # Convert miles to degrees (approximate)
        buffer_distance_degrees = buffer_distance_miles / 69.0
        
        # Create LineString from coordinates
        route_line = LineString(route_coordinates)
        
        return route_line

# Global routing service instance
routing_service = RoutingService() 