from datetime import UTC

from rca_common.schemas import (
    CAUSE_CATEGORIES,
    AnalyzeRequest,
    Evidence,
    Incident,
    LLMResult,
    MetricsSnapshot,
    ServiceStats,
    normalize_category,
)


def test_normalize_category_exact_and_fuzzy():
    assert normalize_category("deployment_regression") == "deployment_regression"
    assert normalize_category("Resource Exhaustion: CPU") == "resource_exhaustion_cpu"
    assert normalize_category("MEMORY LEAK detected") == "resource_exhaustion_memory"
    assert normalize_category("network-latency") == "network_latency"
    assert normalize_category("some alien thing") == "unknown"


def test_llmresult_rejects_bad_confidence():
    good = LLMResult(root_cause="x", cause_category="bug_logic")
    assert 0.0 <= good.confidence <= 1.0
    try:
        LLMResult(root_cause="x", cause_category="bug_logic", confidence=1.5)
        raised = False
    except Exception:
        raised = True
    assert raised


def test_incident_db_roundtrip():
    from datetime import datetime

    now = datetime.now(UTC)
    snapshot = MetricsSnapshot(
        window_start=now,
        window_end=now,
        target=ServiceStats(service="payment", requests=10, error_rate=0.5, p95_ms=100),
        target_baseline=ServiceStats(service="payment"),
    )
    incident = Incident(
        detected_at=now,
        window_start=now,
        window_end=now,
        service="order",
        root_service="payment",
        root_cause="payment is broken",
        cause_category="bug_logic",
        propagation=[],
        evidence=[Evidence(type="log_template", ref="E1", excerpt="boom")],
        metrics=snapshot,
    )
    row = incident.to_db_row()
    assert row["root_service"] == "payment"
    restored = Incident.from_db_row(row)
    assert restored.root_service == "payment"
    assert restored.metrics is not None
    assert restored.metrics.target.error_rate == 0.5


def test_analyze_request_defaults():
    request = AnalyzeRequest(service="payment")
    assert request.trigger == "anomaly"
    assert request.window_minutes == 15
    assert "unknown" in CAUSE_CATEGORIES
