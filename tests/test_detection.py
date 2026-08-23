from rca_common.detection import evaluate_service

KW = dict(z_threshold=3.0, min_samples=5, error_rate_jump=0.15, error_rate_abs=0.10)


def _jittery(n: int, base: float = 100.0) -> list[float]:
    # Real telemetry is never flat — a flat baseline makes z-score undefined.
    return [base + ((i % 3) - 1) * 1.5 for i in range(n)]


def _rows(p95: list[float], requests: list[int], errors: list[int], memory: list[float] | None = None):
    memory = memory or [0.0] * len(p95)
    return [
        {"minute": i, "p95_ms": p, "requests": r, "errors": e, "memory_mb": m}
        for i, (p, r, e, m) in enumerate(zip(p95, requests, errors, memory, strict=False))
    ]


def test_quiet_series_produces_nothing():
    rows = _rows(_jittery(12), [60] * 12, [0] * 12, [120.0 + i * 0.1 for i in range(12)])
    assert evaluate_service("payment", rows, **KW) == []


def test_latency_spike_is_detected():
    rows = _rows(_jittery(10) + [2000.0], [60] * 11, [0] * 11)
    anomalies = evaluate_service("payment", rows, **KW)
    assert [a.metric_name for a in anomalies] == ["p95_latency_ms"]
    assert anomalies[0].service == "payment"
    assert anomalies[0].observed == 2000.0


def test_error_rate_jump_is_detected():
    rows = _rows(_jittery(12), [60] * 12, [0] * 11 + [40])
    anomalies = evaluate_service("payment", rows, **KW)
    assert "error_rate" in [a.metric_name for a in anomalies]


def test_memory_growth_is_detected():
    rows = _rows(
        _jittery(12),
        [60] * 12,
        [0] * 12,
        [100.0 + (i % 3) for i in range(11)] + [1000.0],
    )
    anomalies = evaluate_service("payment", rows, **KW)
    assert "memory_rss_mb" in [a.metric_name for a in anomalies]


def test_idle_minutes_are_ignored():
    # Zero-traffic minutes must not dilute the baseline into triggering.
    rows = _rows([0.0] * 12, [0] * 12, [0] * 12)
    assert evaluate_service("auth", rows, **KW) == []
