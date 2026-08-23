"""Pure statistics for the anomaly detector.

Kept free of IO and third-party deps so the detection math is directly
unit-testable.
"""

from __future__ import annotations

import math
from statistics import median


def mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def stdev(values: list[float]) -> float:
    """Population standard deviation; 0.0 for fewer than two points."""
    if len(values) < 2:
        return 0.0
    m = mean(values)
    return math.sqrt(sum((v - m) ** 2 for v in values) / len(values))


def zscore_last(series: list[float]) -> tuple[float, float, float] | None:
    """Score the last point of a series against the preceding baseline.

    Returns ``(baseline_mean, baseline_stdev, z_score)`` or ``None`` when the
    series is too short or the baseline is constant (nothing to compare to).
    """
    if len(series) < 3:
        return None
    baseline, last = series[:-1], series[-1]
    sigma = stdev(baseline)
    if sigma < 1e-9:
        return None
    mu = mean(baseline)
    return mu, sigma, (last - mu) / sigma


def ewma(series: list[float], alpha: float = 0.5) -> list[float]:
    """Exponentially weighted moving average (used to smooth noisy gauges)."""
    if not series:
        return []
    out = [series[0]]
    for value in series[1:]:
        out.append(alpha * value + (1 - alpha) * out[-1])
    return out


def med(values: list[float]) -> float:
    return float(median(values)) if values else 0.0


def error_rate_is_anomalous(
    recent_rate: float,
    baseline_rate: float,
    jump: float,
    absolute_min: float,
) -> bool:
    """Rule-based check for proportion metrics where z-scores misbehave.

    Fires only when the recent error rate exceeds the baseline by ``jump``
    *and* clears the absolute floor — this avoids alarm on a 0/1-request
    baseline where any error looks like infinity.
    """
    return recent_rate > max(baseline_rate + jump, absolute_min)
