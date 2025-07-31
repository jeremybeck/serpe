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


def total_absolute_curvature(xs: np.ndarray, ys: np.ndarray) -> float:
    """
    Compute the total absolute curvature of a polyline defined by xs, ys in metric units.
    This measures the cumulative change in direction along the road, normalized by path length.
    Returns a value >= 0, where 0 indicates a straight line.
    Lower values indicate mostly straight roads with occasional turns.
    Higher values indicate continuously curvy roads.
    """
    if len(xs) < 3:
        return 0.0
    
    total_curvature = 0.0
    total_path_length = 0.0
    
    for i in range(1, len(xs) - 1):
        # Get three consecutive points
        p1 = np.array([xs[i-1], ys[i-1]])
        p2 = np.array([xs[i], ys[i]])
        p3 = np.array([xs[i+1], ys[i+1]])
        
        # Calculate vectors
        v1 = p2 - p1
        v2 = p3 - p2
        
        # Calculate magnitudes
        mag1 = np.linalg.norm(v1)
        mag2 = np.linalg.norm(v2)
        
        # Skip if either vector is zero
        if mag1 == 0 or mag2 == 0:
            continue
        
        # Add to total path length
        total_path_length += mag1
        
        # Calculate angle between vectors using dot product
        dot_product = np.dot(v1, v2)
        cos_angle = dot_product / (mag1 * mag2)
        
        # Clamp to valid range for arccos
        cos_angle = np.clip(cos_angle, -1.0, 1.0)
        
        # Calculate angle in radians
        angle = np.arccos(cos_angle)
        
        # Add absolute angle to total curvature
        total_curvature += abs(angle)
    
    # Add the last segment length
    if len(xs) >= 2:
        p_last = np.array([xs[-2], ys[-2]])
        p_end = np.array([xs[-1], ys[-1]])
        v_last = p_end - p_last
        total_path_length += np.linalg.norm(v_last)
    
    # Normalize by path length to get curvature density
    # This gives us radians per meter
    if total_path_length > 0:
        curvature_density = total_curvature / total_path_length
        return float(curvature_density)
    else:
        return 0.0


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


def sliding_curvature(xs: np.ndarray, ys: np.ndarray, window_pts: int) -> Tuple[List[float], List[List[Tuple[float, float]]]]:
    """
    Compute curvature density on sliding windows of points.
    Returns a list of curvature density values and corresponding coordinate segments.
    """
    n = len(xs)
    if window_pts < 3 or window_pts > n:
        return [], []
    
    curvatures = []
    segments = []
    
    for i in range(n - window_pts + 1):
        seg_x = xs[i:i + window_pts]
        seg_y = ys[i:i + window_pts]
        curvature = total_absolute_curvature(seg_x, seg_y)
        curvatures.append(curvature)
        segments.append(list(zip(seg_x, seg_y)))
    
    return curvatures, segments


def peak_curvature_density(xs: np.ndarray, ys: np.ndarray, window_pts: int = 50) -> float:
    """
    Compute the peak curvature density over sliding windows.
    This captures the most curvy segment of the road.
    """
    curvatures, _ = sliding_curvature(xs, ys, window_pts)
    if not curvatures:
        return total_absolute_curvature(xs, ys)  # fallback to overall curvature
    return max(curvatures)

