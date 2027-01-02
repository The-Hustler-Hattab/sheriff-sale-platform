"""Dollar-scale prediction intervals with independent finite-sample calibration."""

import math

import numpy as np

from .engine import Vector

METHODS = ("split", "quantile", "cqr")
LEVELS = (80, 90)
type Bounds = tuple[Vector, Vector]


def correction(y: Vector, point: Vector, raw: Bounds, level: int, method: str) -> float:
    """Finite-sample rank with nonnegative CQR expansion."""
    if method not in METHODS or level not in LEVELS:
        raise ValueError("Unknown interval")
    if method == "quantile":
        return 0.0
    rank = math.ceil((len(y) + 1) * level / 100)
    if rank > len(y):
        raise ValueError("Insufficient calibration")
    low, high = raw
    scores = abs(y - point) if method == "split" else np.maximum(low - y, y - high)
    if not np.isfinite(scores).all():
        raise ValueError("Invalid residual")
    return max(0.0, float(np.sort(scores)[rank - 1]))


def constrain(point: Vector, raw: Bounds, method: str, delta: float) -> Bounds:
    """Enforce positive cents and enclose the point even for crossing quantiles."""
    if np.any(point < 0.01) or not np.isfinite(point).all():
        raise ValueError("Invalid point")
    low, high = (point, point) if method == "split" else raw
    return np.maximum(0.01, np.round(np.minimum(point, low - delta), 2)), np.round(
        np.maximum(point, high + delta), 2
    )


def interval_stats(y: Vector, b: Bounds, level: int) -> dict[str, float]:
    """Coverage, both miss directions, sharpness and proper interval score."""
    lo, hi = b
    width = hi - lo
    score = width + 2 / (1 - level / 100) * (
        np.maximum(lo - y, 0) + np.maximum(y - hi, 0)
    )
    return dict(
        n=len(y),
        coverage=float(np.mean((y >= lo) & (y <= hi))),
        under=float(np.mean(y > hi)),
        over=float(np.mean(y < lo)),
        median_width=float(np.median(width)),
        relative_width=float(np.median(width / y)),
        score=float(np.mean(score)),
    )


def choose(
    y: Vector, point: Vector, raw: Bounds, parcel: Vector
) -> tuple[str, dict[str, dict[str, float]]]:
    """Rank interval methods on later validation parcels only."""
    second = np.arange(len(y)) >= len(y) // 2
    first = ~np.isin(parcel, parcel[second])
    scores: dict[str, dict[str, float]] = {}
    for method in METHODS:
        shift = correction(
            y[first], point[first], (raw[0][first], raw[1][first]), 80, method
        )
        bounds = constrain(point, raw, method, shift)
        scores[method] = interval_stats(
            y[second], (bounds[0][second], bounds[1][second]), 80
        )
    return min(scores, key=lambda k: scores[k]["score"]), scores
