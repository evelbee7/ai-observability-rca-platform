"""Detection logic: per-minute series -> anomaly records.

Pure functions over plain data so the math is unit-testable without any
infrastructure. Three checks per service:

- p95 latency  — z-score of the last active minute vs trailing baseline
- error rate   — rule-based jump (z-scores misbehave on proportions)
- memory (RSS) — z-score over EWMA-smoothed series

Minutes without traffic are excluded from baselines; a minimum number of
active baseline samples is required before any verdict is emitted.
"""

from __future__ import annotations

from rca_common import stats
from rca_common.schemas import AnomalyInfo


def evaluate_latency(
    p95_series: list[float], requests: list[int], z_threshold: float, min_samples: int
) -> AnomalyInfo | None:
    active = [value for value, reqs in zip(p95_series, requests, strict=False) if reqs > 0]
    if len(active) < max(min_samples, 3):
        return None
    result = stats.zscore_last(active)
    if result is None:
        return None
    baseline_mean, _sigma, z = result
    if z >= z_threshold:
        return AnomalyInfo(
            metric_name="p95_latency_ms",
            observed=active[-1],
            baseline=baseline_mean,
            z_score=z,
            direction="up",
        )
    return None


def evaluate_error_rate(
    rates: list[float], requests: list[int], jump: float, absolute_min: float
) -> AnomalyInfo | None:
    active = [
        (value, reqs) for value, reqs in zip(rates, requests, strict=False) if reqs > 0
    ]
    if len(active) < 3:
        return None
    recent = active[-1][0]
    baseline = stats.med([value for value, _ in active[:-1]])
    if stats.error_rate_is_anomalous(recent, baseline, jump, absolute_min):
        return AnomalyInfo(
            metric_name="error_rate",
            observed=recent,
            baseline=baseline,
            z_score=0.0,  # rule-based check, no z-score
            direction="up",
        )
    return None


def evaluate_memory(
    memory_series: list[float], z_threshold: float, min_samples: int
) -> AnomalyInfo | None:
    series = [value for value in memory_series if value > 0]
    if len(series) < max(min_samples, 3):
        return None
    smoothed = stats.ewma(series, alpha=0.6)
    result = stats.zscore_last(smoothed)
    if result is None:
        return None
    baseline_mean, _sigma, z = result
    if z >= z_threshold:
        return AnomalyInfo(
            metric_name="memory_rss_mb",
            observed=smoothed[-1],
            baseline=baseline_mean,
            z_score=z,
            direction="up",
        )
    return None


def evaluate_service(
    service: str,
    minute_rows: list[dict],
    *,
    z_threshold: float,
    min_samples: int,
    error_rate_jump: float,
    error_rate_abs: float,
) -> list[AnomalyInfo]:
    """Run all checks over per-minute aggregates for one service.

    ``minute_rows`` are dicts with keys ``minute, requests, errors, p95_ms,
    memory_mb`` sorted ascending by minute (memory may be missing -> 0).
    """
    anomalies: list[AnomalyInfo] = []
    p95 = [float(row.get("p95_ms") or 0.0) for row in minute_rows]
    requests = [int(row.get("requests") or 0) for row in minute_rows]
    errors = [int(row.get("errors") or 0) for row in minute_rows]
    memory = [float(row.get("memory_mb") or 0.0) for row in minute_rows]
    rates = [e / r if r > 0 else 0.0 for e, r in zip(errors, requests, strict=False)]

    for info in (
        evaluate_latency(p95, requests, z_threshold, min_samples),
        evaluate_error_rate(rates, requests, error_rate_jump, error_rate_abs),
        evaluate_memory(memory, z_threshold, min_samples),
    ):
        if info is not None:
            info.service = service
            anomalies.append(info)
    return anomalies
