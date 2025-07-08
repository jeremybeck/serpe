import pandas as pd
import geopandas as gpd
import numpy as np
from .fetch_roads import extract_road_geometry
from .fractal import resample, sliding_fd, fractal_dim, total_absolute_curvature, peak_curvature_density
from shapely.geometry import LineString, MultiLineString
from typing import Union


def discover_top_roads(
    G,
    edges: gpd.GeoDataFrame,
    min_len_mi: float,
    min_speed_kph: float,
    peak_window_mi: float
) -> pd.DataFrame:
    """
    Batch‐discover twisty roads using the graph‐extracted geometry (approach A).

    Args:
        G: OSMnx graph (projected to EPSG:4326) from get_graph()
        edges: GeoDataFrame of edges with 'length' & 'speed_kph'
        min_len_mi: minimum total road length in miles
        min_speed_kph: minimum average speed (kph)
        peak_window_mi: window size in miles for peak FD

    Returns:
        GeoDataFrame of roads with columns:
        ['road_name','length_mi','avg_speed_kph','fd_overall','fd_peak','curvature_avg','curvature_peak','geometry']
    """
    print(f"discover_top_roads: Starting with {len(edges)} edges")
    
    # explode names into a flat list
    ed = edges.explode('name').rename(columns={'name':'road_name'})
    ed = ed[ed['road_name'].notna()].copy()
    
    print(f"discover_top_roads: After explode, {len(ed)} edges with names")

    # collect unique road names
    road_names = ed['road_name'].unique()  # type: ignore
    print(f"discover_top_roads: Found {len(road_names)} unique road names")
    

    
    results = []

    for name in road_names:
        # raw metrics: sum lengths, weighted avg speed
        subset = ed[ed['road_name'] == name]
        length_m = subset['length'].sum()
        length_mi = length_m * 0.000621371
        if length_m == 0:
            continue
        avg_speed = (subset['speed_kph'] * subset['length']).sum() / length_m

        # threshold filter
        if length_mi < min_len_mi or avg_speed < min_speed_kph:
            continue

        # extract ordered geometry via graph path
        geom = extract_road_geometry(G, edges, name)
        if geom is None:
            continue

        # compute FD on projected coords (Web Mercator)
        # project LineString coords
        if isinstance(geom, LineString):
            coords_ll = list(geom.coords)
        elif isinstance(geom, MultiLineString):
            # MultiLineString: flatten
            coords_ll = []
            for part in geom.geoms:
                coords_ll.extend(list(part.coords))
        else:
            # Handle other geometry types - try to get coordinates safely
            try:
                if hasattr(geom, 'coords'):
                    coords_ll = list(geom.coords)
                elif hasattr(geom, 'geoms'):
                    # GeometryCollection or other multi-part geometry
                    coords_ll = []
                    for part in geom.geoms:
                        if hasattr(part, 'coords'):
                            coords_ll.extend(list(part.coords))
                else:
                    # Skip this road if we can't extract coordinates
                    if 'CO 92' in str(name) or 'State Highway 92' in str(name) or '92' in str(name):
                        print(f"  {name}: Cannot extract coordinates from geometry type {type(geom)}")
                    continue
            except Exception as e:
                if 'CO 92' in str(name) or 'State Highway 92' in str(name) or '92' in str(name):
                    print(f"  {name}: Error extracting coordinates: {e}")
                continue



        # transform to WebMercator for metric
        transformer = gpd.GeoSeries([geom], crs='EPSG:4326').to_crs('EPSG:3857').geometry.iloc[0]
        
        # Handle projected geometry coordinates safely
        if isinstance(transformer, LineString):
            coords_m = list(transformer.coords)
        elif isinstance(transformer, MultiLineString):
            # MultiLineString: flatten all parts
            coords_m = []
            for part in transformer.geoms:
                coords_m.extend(list(part.coords))
        else:
            # Handle other geometry types safely
            try:
                if hasattr(transformer, 'coords'):
                    coords_m = list(transformer.coords)
                elif hasattr(transformer, 'geoms'):
                    # GeometryCollection or other multi-part geometry
                    coords_m = []
                    for part in transformer.geoms:
                        if hasattr(part, 'coords'):
                            coords_m.extend(list(part.coords))
                else:
                    # Skip this road if we can't extract coordinates from projected geometry
                    if 'CO 92' in str(name) or 'State Highway 92' in str(name) or '92' in str(name):
                        print(f"  {name}: Cannot extract coordinates from projected geometry type {type(transformer)}")
                    continue
            except Exception as e:
                if 'CO 92' in str(name) or 'State Highway 92' in str(name) or '92' in str(name):
                    print(f"  {name}: Error extracting projected coordinates: {e}")
                continue

        # resample
        pts = resample(coords_m, spacing_m=10)
        xs = np.array([p[0] for p in pts])
        ys = np.array([p[1] for p in pts])
        fd_ovr = fractal_dim(xs, ys)

        # peak FD
        win_pts = max(2, int(peak_window_mi * 1609 / 10))
        fds, _ = sliding_fd(xs, ys, win_pts)
        fd_pk = max(fds) if fds else fd_ovr

        # curvature metrics
        curv_avg = total_absolute_curvature(xs, ys)
        curv_peak = peak_curvature_density(xs, ys, window_pts=50)



        results.append({
            'road_name': name,
            'length_mi': length_mi,
            'avg_speed_kph': avg_speed,
            'fd_overall': fd_ovr,
            'fd_peak': fd_pk,
            'curvature_avg': curv_avg,
            'curvature_peak': curv_peak,
            # keep original lat/lon geometry for display
            'geometry': geom
        })

    print(f"discover_top_roads: Found {len(results)} roads that passed all filters")

    # build GeoDataFrame
    if not results:
        return pd.DataFrame(results)

    roads = pd.DataFrame(results)
    roads = gpd.GeoDataFrame(roads, geometry='geometry', crs='EPSG:4326')

    # sort by peak twistiness
    roads = roads.sort_values(['fd_peak','fd_overall'], ascending=False)
    return roads

