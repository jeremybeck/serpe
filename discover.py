import pandas as pd
import geopandas as gpd
import numpy as np
from fetch_roads import extract_road_geometry
from fractal import resample, sliding_fd, fractal_dim
from shapely.geometry import LineString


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
        ['road_name','length_mi','avg_speed_kph','fd_overall','fd_peak','geometry']
    """
    # explode names into a flat list
    ed = edges.explode('name').rename(columns={'name':'road_name'})
    ed = ed[ed['road_name'].notna()].copy()

    # collect unique road names
    road_names = ed['road_name'].unique()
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
        else:
            # MultiLineString: flatten
            coords_ll = []
            for part in geom.geoms:
                coords_ll.extend(list(part.coords))

        # transform to WebMercator for metric
        transformer = gpd.GeoSeries([geom], crs='EPSG:4326').to_crs('EPSG:3857').geometry.iloc[0]
        coords_m = list(transformer.coords)

        # resample
        pts = resample(coords_m, spacing_m=10)
        xs = np.array([p[0] for p in pts])
        ys = np.array([p[1] for p in pts])
        fd_ovr = fractal_dim(xs, ys)

        # peak FD
        win_pts = max(2, int(peak_window_mi * 1609 / 10))
        fds, _ = sliding_fd(xs, ys, win_pts)
        fd_pk = max(fds) if fds else fd_ovr

        results.append({
            'road_name': name,
            'length_mi': length_mi,
            'avg_speed_kph': avg_speed,
            'fd_overall': fd_ovr,
            'fd_peak': fd_pk,
            # keep original lat/lon geometry for display
            'geometry': geom
        })

    # build GeoDataFrame
    if not results:
        return pd.DataFrame(results)

    roads = pd.DataFrame(results)
    roads = gpd.GeoDataFrame(roads, geometry='geometry', crs='EPSG:4326')

    # sort by peak twistiness
    roads = roads.sort_values(['fd_peak','fd_overall'], ascending=False)
    return roads

