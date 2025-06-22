# discover.py

import pandas as pd
import geopandas as gpd
import numpy as np
from shapely.ops import unary_union
from fractal import resample, sliding_fd, fractal_dim

def discover_top_roads(
    edges: gpd.GeoDataFrame,
    min_len_mi: float,
    min_speed_kph: float,
    peak_window_mi: float
) -> pd.DataFrame:
    """
    Batch‐process all named roads in `edges`:
    1. Explode out each name/ref into 'road_name'
    2. Sum segment 'length' and compute weighted avg speed_kph
    3. Dissolve geometry purely for shape
    4. Filter by thresholds
    5. Compute fractal_dim overall and in sliding windows
    6. Return sorted DataFrame
    """
    # 1) Explode names/ref
    ed = edges.explode('name').rename(columns={'name':'road_name'})
    ed = ed[ed['road_name'].notna()].copy()

    # 2) Raw metrics from edge lengths
    grp = ed.groupby('road_name')
    length_m = grp['length'].sum().rename('length_m')
    # weighted avg speed: sum(speed*length)/sum(length)
    avg_speed = (grp.apply(lambda df: (df['speed_kph'] * df['length']).sum() / df['length'].sum())
                    .rename('avg_speed_kph'))

    # 3) Dissolve geometry for shape only
    roads = (
        ed
        .dissolve(by='road_name', as_index=False)
        .loc[:, ['road_name', 'geometry']]
    )
    roads = gpd.GeoDataFrame(roads, geometry='geometry', crs=edges.crs)

    # 4) Attach raw metrics & convert length to miles
    roads = roads.merge(length_m, on='road_name')
    roads['length_mi'] = roads['length_m'] * 0.000621371
    roads = roads.merge(avg_speed, on='road_name')

    # 5) Filter by user thresholds
    roads = roads[
        (roads['length_mi'] >= min_len_mi) &
        (roads['avg_speed_kph'] >= min_speed_kph)
    ].copy()

    # 6) Fractal dimensions
    fd_overall, fd_peak = [], []
    for geom in roads.geometry:
        # flatten MultiLineString if needed
        coords = []
        if hasattr(geom, 'geoms'):
            for part in geom.geoms:
                coords.extend(list(part.coords))
        else:
            coords.extend(list(geom.coords))

        pts = resample(coords, spacing_m=10)
        xs = np.array([p[0] for p in pts])
        ys = np.array([p[1] for p in pts])

        overall = fractal_dim(xs, ys)
        win_pts  = max(2, int(peak_window_mi * 1609 / 10))
        fds, _   = sliding_fd(xs, ys, win_pts)
        peak     = max(fds) if fds else overall

        fd_overall.append(overall)
        fd_peak.append(peak)

    roads['fd_overall'] = fd_overall
    roads['fd_peak']    = fd_peak

    # 7) Sort by the twistiest first
    roads = roads.sort_values(['fd_peak', 'fd_overall'], ascending=False)

    return roads

