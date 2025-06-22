# fractal.py

import numpy as np
import math
from geopy.distance import geodesic
from typing import List, Tuple

def fractal_dim(xs: np.ndarray, ys: np.ndarray) -> float:
    """
    Compute fractal dimension of a polyline (xs, ys) in metric units.
    Returns D >= 1 (straight line → 1.0).
    """
    if len(xs) < 2:
        return 1.0
    # segment lengths
    ds = np.hypot(np.diff(xs), np.diff(ys))
    L = ds.sum()
    # end‐to‐end chord
    chord = math.hypot(xs[-1] - xs[0], ys[-1] - ys[0])
    if L <= 0 or chord <= 0:
        return 1.0
    inc = math.log(L / chord) / math.log(2)
    return 1.0 + inc

def resample(coords: List[Tuple[float, float]], spacing_m: float = 10) -> List[Tuple[float, float]]:
    """
    Uniformly resample a list of (lon, lat) or (x, y) coords by minimum spacing.
    Uses geodesic for lat/lon, planar for projected coords.
    """
    out = [coords[0]]
    for pt in coords[1:]:
        prev = out[-1]
        # detect geographic vs metric
        latlon = (-90 <= prev[1] <= 90) and (-90 <= pt[1] <= 90)
        if latlon:
            try:
                dist = geodesic((prev[1], prev[0]), (pt[1], pt[0])).meters
            except Exception:
                dx, dy = pt[0] - prev[0], pt[1] - prev[1]
                dist = math.hypot(dx, dy)
        else:
            dx, dy = pt[0] - prev[0], pt[1] - prev[1]
            dist = math.hypot(dx, dy)
        if dist >= spacing_m:
            out.append(pt)
    # drop last if identical to first
    if len(out) > 1 and out[0] == out[-1]:
        out.pop()
    return out

def sliding_fd(xs: np.ndarray, ys: np.ndarray, window_pts: int):
    """
    Slide a window of length window_pts along (xs, ys) and compute FD for each.
    Returns (list_of_FD, list_of_segments).
    """
    n = len(xs)
    if window_pts < 2 or window_pts > n:
        return [], []
    fds, segs = [], []
    for i in range(n - window_pts + 1):
        seg_x = xs[i : i + window_pts]
        seg_y = ys[i : i + window_pts]
        fds.append(fractal_dim(seg_x, seg_y))
        segs.append(list(zip(seg_x, seg_y)))
    return fds, segs

