"""Physical-metre radius scoring on paths, independent of display smoothing.

Coordinates passed to score_path are [longitude, latitude]. Local tangent-plane
metres avoid Web Mercator's latitude-dependent distortion of radius thresholds.
"""
import math
import numpy as np

from . import score_config as cfg


def metric_points(lonlat):
    points = np.asarray(lonlat, dtype=float)
    if points.ndim != 2 or points.shape[1] != 2 or len(points) < 2 or not np.isfinite(points).all():
        raise ValueError('A finite, connected LineString with at least two points is required')
    origin = points[0]
    scale = math.cos(math.radians(float(np.mean(points[:, 1]))))
    return np.radians(points - origin) * np.array([6371008.8 * scale, 6371008.8])


def resample_metric(points):
    points = np.asarray(points, dtype=float)
    cumulative = np.concatenate(([0.0], np.cumsum(np.hypot(*np.diff(points, axis=0).T))))
    keep = np.concatenate(([True], np.diff(cumulative) > 1e-9))
    points, cumulative = points[keep], cumulative[keep]
    if len(points) < 2:
        raise ValueError('A positive-length path is required')
    distances = np.concatenate((np.arange(0, cumulative[-1], cfg.SAMPLE_M), [cumulative[-1]]))
    sampled = np.column_stack([np.interp(distances, cumulative, points[:, axis]) for axis in (0, 1)])
    return sampled, distances


def radius_bins(points):
    """Three-point circumradius, 30m neighbours, then a five-sample median."""
    n = len(points)
    offset = round(cfg.RADIUS_NEIGHBOUR_M / cfg.SAMPLE_M)
    # Short paths cannot furnish the full estimator; use the widest real triplet.
    offset = min(offset, (n - 1) // 2)
    if offset < 1:
        return np.ones(max(0, n - 1), dtype=np.int8)
    centers = np.clip(np.arange(n), offset, n - offset - 1)
    a, b, c = points[centers - offset], points[centers], points[centers + offset]
    ab, bc, ac = np.linalg.norm(b-a, axis=1), np.linalg.norm(c-b, axis=1), np.linalg.norm(c-a, axis=1)
    cross = np.abs((b[:, 0]-a[:, 0])*(c[:, 1]-a[:, 1]) - (b[:, 1]-a[:, 1])*(c[:, 0]-a[:, 0]))
    radii = np.divide(ab*bc*ac, 2*cross, out=np.full(n, np.inf), where=cross > 1e-6)
    # Clipped endpoint medians match the geometry-only prototype convention.
    half = cfg.RADIUS_MEDIAN_SAMPLES // 2
    padded = np.pad(radii, half, constant_values=np.nan)
    smooth = np.nanmedian(np.lib.stride_tricks.sliding_window_view(padded, 2*half+1), axis=1)[:-1]
    bins = np.ones(n-1, dtype=np.int8)
    for threshold in cfg.RADIUS_THRESHOLDS_M[:3]:
        bins += smooth <= threshold
    bins += smooth < cfg.RADIUS_THRESHOLDS_M[3]
    return bins


def integral_at(distances, values, positions):
    prefix = np.concatenate(([0.0], np.cumsum(np.diff(distances)*values)))
    return np.interp(positions, distances, prefix)


def best_window(distances, weights, window_m=None):
    width = min(float(distances[-1]), window_m or cfg.HEADLINE_WINDOW_MI*cfg.METRES_PER_MILE)
    starts = np.unique(np.concatenate(([0.0, distances[-1]-width],
                                       distances[distances+width <= distances[-1]],
                                       distances[distances >= width]-width)))
    integrals = integral_at(distances, weights, starts+width) - integral_at(distances, weights, starts)
    # Earliest equal-density window, robust to prefix-sum roundoff.
    index = int(np.flatnonzero(integrals >= np.max(integrals)-1e-8)[0])
    return [float(starts[index]), float(starts[index]+width)], float(integrals[index]/width*cfg.METRES_PER_MILE)


def display_runs(distances, bins, smooth=True):
    bins = np.asarray(bins).copy()
    if smooth:
        centers = (distances[:-1]+distances[1:])/2
        low = np.maximum(0, centers-cfg.DISPLAY_RUN_MIN_M/2)
        high = np.minimum(distances[-1], centers+cfg.DISPLAY_RUN_MIN_M/2)
        shares = np.column_stack([integral_at(distances, bins == bucket, high) -
                                  integral_at(distances, bins == bucket, low) for bucket in range(1, 6)])
        bins = 5-np.argmax(shares[:, ::-1], axis=1)
    runs = []
    for index, bucket in enumerate(bins):
        if runs and runs[-1][2] == int(bucket):
            runs[-1][1] = float(distances[index+1])
        else:
            runs.append([float(distances[index]), float(distances[index+1]), int(bucket)])
    if not smooth:
        return runs
    while len(runs) > 1:
        short = next((i for i, r in enumerate(runs) if r[1]-r[0] < cfg.DISPLAY_RUN_MIN_M-1e-7), None)
        if short is None:
            break
        neighbours = [i for i in (short-1, short+1) if 0 <= i < len(runs)]
        chosen = max(neighbours, key=lambda i: (runs[i][2], -i))
        bucket = runs[chosen][2]
        runs[short][2] = bucket
        merged = []
        for run in runs:
            if merged and merged[-1][2] == run[2]:
                merged[-1][1] = run[1]
            else:
                merged.append(run.copy())
        runs = merged
    return runs


def hairpin_candidates(points, distances):
    offset = round(cfg.HAIRPIN_WINDOW_M/2/cfg.SAMPLE_M)
    tangent = round(cfg.RADIUS_NEIGHBOUR_M/cfg.SAMPLE_M)
    events = []
    active = False
    for index in range(offset, len(points)-offset):
        before = points[index-offset+tangent]-points[index-offset]
        after = points[index+offset]-points[index+offset-tangent]
        angle = abs(math.degrees(math.atan2(before[0]*after[1]-before[1]*after[0], float(before@after))))
        match = angle >= cfg.HAIRPIN_MIN_DEGREES and distances[index+offset]-distances[index-offset] <= cfg.HAIRPIN_WINDOW_M+1e-6
        if match and not active:
            events.append({'distance_m': float(distances[index]), 'angle_degrees': angle,
                           'start_m': float(distances[index-offset]), 'end_m': float(distances[index+offset]),
                           'point': points[index].tolist()})
        active = match
    return events


def exclude_hairpins(events, junction_points=(), source_spans=()):
    junctions = np.asarray(junction_points, dtype=float).reshape(-1, 2)
    accepted, excluded = [], []
    for event in events:
        reason = None
        if len(junctions) and np.min(np.linalg.norm(junctions-np.asarray(event['point']), axis=1)) <= cfg.JUNCTION_EXCLUSION_M:
            reason = 'junction'
        overlap = [span for span in source_spans if span['start_m'] <= event['end_m'] and span['end_m'] >= event['start_m']]
        if any(str(s.get('highway', '')).endswith('_link') for s in overlap):
            reason = 'link'
        if len({s['way_id'] for s in overlap if str(s.get('oneway', '')).lower() in {'yes', '1', 'true', '-1'}}) >= 2:
            reason = 'divided'
        (excluded if reason else accepted).append({**event, **({'excluded': reason} if reason else {})})
    return accepted, excluded


def score_metric(points, *, junction_points=(), junction_lookup=None, source_spans=(), smooth_display=True, include_bins=False):
    sampled, distances = resample_metric(points)
    bins = radius_bins(sampled)
    weights = np.asarray(cfg.BUCKET_WEIGHTS)[bins-1]
    best, peak = best_window(distances, weights)
    candidates = hairpin_candidates(sampled, distances)
    if junction_lookup is not None:
        junction_points = junction_lookup(candidates)
    accepted, excluded = exclude_hairpins(candidates, junction_points, source_spans)
    in_window = sum(best[0] <= event['distance_m'] <= best[1] for event in accepted)
    step = 1+sum(peak >= threshold for threshold in cfg.LABEL_THRESHOLDS)
    if cfg.SHOW_HAIRPINS and in_window >= cfg.HAIRPIN_FLOOR_N:
        step = max(4, step)
    lengths = np.diff(distances)
    result = {'peak_density': peak, 'overall_density': float(np.sum(lengths*weights)/distances[-1]*cfg.METRES_PER_MILE),
              'label_step': step, 'best_stretch_start_m': best[0], 'best_stretch_end_m': best[1],
              'curvy_length_m': float(np.sum(lengths[bins > 1])), 'scored_length_m': float(distances[-1]),
              'hairpin_count': len(accepted), 'hairpin_window_count': in_window,
              'display_runs': display_runs(distances, bins, smooth_display),
              'hairpin_events': accepted, 'excluded_hairpins': excluded}
    if include_bins:
        result.update(raw_bins=bins.tolist(), distances=distances.tolist())
    return result


def score_path(lonlat, **options):
    return score_metric(metric_points(lonlat), **options)
