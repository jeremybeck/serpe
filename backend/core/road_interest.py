"""Shared filtering for roads that are too straight and simple to recommend."""

from __future__ import annotations

import os
from typing import Any

DEFAULT_MIN_INTERESTING_CURVATURE_PEAK = 0.003
DEFAULT_MIN_INTERESTING_COMPLEXITY = 1.08


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def min_interesting_curvature_peak() -> float:
    return _env_float("SERPE_MIN_INTERESTING_CURVATURE_PEAK", DEFAULT_MIN_INTERESTING_CURVATURE_PEAK)


def min_interesting_complexity() -> float:
    return _env_float("SERPE_MIN_INTERESTING_COMPLEXITY", DEFAULT_MIN_INTERESTING_COMPLEXITY)


def is_interesting_road(
    *,
    curvature_peak: Any,
    fd_peak: Any,
    fd_overall: Any,
    min_curvature_peak: float | None = None,
    min_complexity: float | None = None,
) -> bool:
    """Return False only for roads that are both straight and geometrically simple."""
    min_curvature_peak = min_interesting_curvature_peak() if min_curvature_peak is None else min_curvature_peak
    min_complexity = min_interesting_complexity() if min_complexity is None else min_complexity
    curvature_value = _float_or_default(curvature_peak, 0.0)
    complexity_value = max(_float_or_default(fd_peak, 1.0), _float_or_default(fd_overall, 1.0))
    return curvature_value >= min_curvature_peak or complexity_value >= min_complexity


def _float_or_default(value: Any, default: float) -> float:
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
