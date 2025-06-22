# ========== fractal.py ==========
import numpy as np
import math
from geopy.distance import geodesic
from typing import List, Tuple


def fractal_dim(xs: np.ndarray, ys: np.ndarray) -> float:
    """
    Compute the fractal dimension of a polyline defined by xs, ys in metric units.
    Returns D >= 1, where D=1 for a straight line.
    """
    if len(xs) < 2:
        return 1.0
    # segment lengths
    d = np.hypot(np.diff(xs), np.diff(ys))
    L = d.sum()
    # chord length
    chord = math.hypot(xs[-1] - xs[0], ys[-1] - ys[0])
    if L <= 0 or chord <= 0:
        return 1.0
    inc = math.log(L / chord) / math.log(2)
    return 1.0 + inc


def resample(coords: List[Tuple[float, float]], spacing_m: float = 10) -> List[Tuple[float, float]]:
    """
    Uniformly resample a list of coordinates by minimum distance.
    Uses geodesic for lat/lon, planar for projected coords.
    """
    out = [coords[0]]
    for pt in coords[1:]:
        prev = out[-1]
        # detect geographic vs metric by latitude range
        latlon = (-90.0 <= prev[1] <= 90.0) and (-90.0 <= pt[1] <= 90.0)
        if latlon:
            try:
                dist_m = geodesic((prev[1], prev[0]), (pt[1], pt[0])).meters
            except Exception:
                dx = pt[0] - prev[0]
                dy = pt[1] - prev[1]
                dist_m = math.hypot(dx, dy)
        else:
            dx = pt[0] - prev[0]
            dy = pt[1] - prev[1]
            dist_m = math.hypot(dx, dy)
        if dist_m >= spacing_m:
            out.append(pt)
    # drop duplicate end if loops back to start
    if len(out) > 1 and out[0] == out[-1]:
        out = out[:-1]
    return out


def sliding_fd(xs: np.ndarray, ys: np.ndarray, window_pts: int) -> Tuple[List[float], List[List[Tuple[float, float]]]]:
    """
    Compute fractal dimension on sliding windows of points.
    Returns a list of FD values and corresponding coordinate segments.
    """
    n = len(xs)
    if window_pts < 2 or window_pts > n:
        return [], []
    fds = []
    segments = []
    for i in range(n - window_pts + 1):
        seg_x = xs[i:i + window_pts]
        seg_y = ys[i:i + window_pts]
        fds.append(fractal_dim(seg_x, seg_y))
        segments.append(list(zip(seg_x, seg_y)))
    return fds, segments

