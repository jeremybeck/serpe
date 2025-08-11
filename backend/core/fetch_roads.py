# ========== fetch_roads.py ==========
"""
Module: fetch_roads
Functions to load and extract ordered road geometry from OSMnx graphs.
"""
import osmnx as ox
import networkx as nx
from shapely.ops import unary_union
from shapely.geometry import LineString, MultiLineString
from itertools import chain
import logging

# Set up logging
logger = logging.getLogger(__name__)

def get_graph(place: str, dist_m: float = 80000) -> nx.MultiDiGraph:
    """Fetch a road graph without simplifying; caller controls simplification."""
    try:
        G = ox.graph_from_address(
            place,
            dist=dist_m,
            dist_type='bbox',
            network_type='drive',
            simplify=False,
        )
    except Exception:
        gdf = ox.geocode_to_gdf(place)
        if gdf.empty:
            raise ValueError(f"Could not geocode '{place}'")
        poly = gdf.geometry.iloc[0].buffer(dist_m)
        G = ox.graph_from_polygon(poly, network_type='drive', simplify=False)
    return ox.project_graph(G, to_crs='epsg:4326')


def get_named_edges(G: nx.MultiDiGraph):
    edges = ox.graph_to_gdfs(G, nodes=False)
    edges = edges[edges.geometry.notnull()]
    edges = edges[(edges['name'].notna()) | (edges['ref'].notna())]
    return edges


def extract_road_geometry(G: nx.MultiDiGraph, edges, road_name: str):
    """
    Extract the single most continuous ordered path for a named road.
    Falls back to geometry union if graph pathing fails.
    """
    try:
        # filter edges with matching name or ref
        def match(val):
            if isinstance(val, list):
                return road_name in val
            return val == road_name
        subset = edges[edges['name'].apply(match) | edges['ref'].apply(match)]
        if subset.empty:
            return None
        
        # For roads with many segments, limit path finding to avoid timeouts
        if len(subset) > 1000:
            logger.info(f"Road {road_name} has {len(subset)} segments - using union fallback")
            # For very large roads, use union directly to preserve all geometry
            try:
                merged = unary_union(subset.geometry.values)
                # Validate the merged geometry
                if merged is None or merged.is_empty:
                    logger.warning(f"Road {road_name}: Union resulted in empty geometry")
                    return None
                return merged
            except Exception as e:
                logger.error(f"Road {road_name}: Union failed: {e}")
                return None
        
        # build subgraph of nodes
        node_pairs = [(u, v) for u, v, _ in subset.index]
        nodes = set(chain.from_iterable(node_pairs))
        sub = G.subgraph(nodes)
        
        # find longest simple path by node count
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
            # stitch geometries in order
            coords = []
            for u, v in zip(best_path[:-1], best_path[1:]):
                try:
                    data = G[u][v][0]
                    geom = data.get('geometry') or LineString([
                        (G.nodes[u]['x'], G.nodes[u]['y']),
                        (G.nodes[v]['x'], G.nodes[v]['y'])
                    ])
                    # Handle different geometry types safely
                    if hasattr(geom, 'coords'):
                        coords.extend(list(geom.coords))
                    elif hasattr(geom, 'geoms'):
                        # MultiLineString or other multi-part geometry
                        for part in geom.geoms:
                            if hasattr(part, 'coords'):
                                coords.extend(list(part.coords))
                except Exception as e:
                    logger.warning(f"Road {road_name}: Error processing edge {u}-{v}: {e}")
                    continue
            
            if len(coords) < 2:
                logger.warning(f"Road {road_name}: Insufficient coordinates from path: {len(coords)}")
                # Fall back to union
                pass
            else:
                try:
                    return LineString(coords)
                except Exception as e:
                    logger.warning(f"Road {road_name}: Failed to create LineString: {e}")
                    # Fall back to union
        
        # fallback: dissolve all segments
        logger.info(f"Path finding failed for {road_name}, using union fallback")
        try:
            merged = unary_union(subset.geometry.values)
            # Validate the merged geometry
            if merged is None or merged.is_empty:
                logger.warning(f"Road {road_name}: Union resulted in empty geometry")
                return None
            return merged
        except Exception as e:
            logger.error(f"Road {road_name}: Union fallback failed: {e}")
            return None
            
    except Exception as e:
        logger.error(f"Road {road_name}: Unexpected error in extract_road_geometry: {e}")
        return None

