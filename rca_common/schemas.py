"""Domain models shared across services.

Two important design rules live here:

1. ``LLMResult`` intentionally contains **no numeric telemetry**. Every number
   in an incident comes from ClickHouse via ``MetricsSnapshot`` (filled by
   deterministic code). The LLM produces reasoning, categories, relationships
   and prose — things models are good at — never measurements.
2. Evidence is referenced by id (``E1``, ``E2`` ...). The LLM only returns
   ``evidence_ids``; the engine attaches the real evidence objects it put
   into the prompt, which makes fabricated evidence structurally impossible.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

CAUSE_CATEGORIES: list[str] = [
    "deployment_regression",
    "resource_exhaustion_cpu",
    "resource_exhaustion_memory",
    "network_latency",
    "downstream_timeout",
    "upstream_error_propagation",
    "database_saturation",
    "bug_logic",
    "capacity_scaling",
    "unknown",
]

_CATEGORY_KEYWORDS: list[tuple[str, str]] = [
    ("cpu", "resource_exhaustion_cpu"),
    ("memory", "resource_exhaustion_memory"),
    ("oom", "resource_exhaustion_memory"),
    ("ram", "resource_exhaustion_memory"),
    ("leak", "resource_exhaustion_memory"),
    ("network", "network_latency"),
    ("latency", "network_latency"),
    ("deploy", "deployment_regression"),
    ("release", "deployment_regression"),
    ("version", "deployment_regression"),
    ("upstream", "upstream_error_propagation"),
    ("propagat", "upstream_error_propagation"),
    ("timeout", "downstream_timeout"),
    ("downstream", "downstream_timeout"),
    ("database", "database_saturation"),
    ("db", "database_saturation"),
    ("sql", "database_saturation"),
    ("bug", "bug_logic"),
    ("exception", "bug_logic"),
    ("crash", "bug_logic"),
    ("logic", "bug_logic"),
    ("capacity", "capacity_scaling"),
    ("scal", "capacity_scaling"),
]


def normalize_category(raw: str) -> str:
    """Map a free-form LLM category string onto the canonical taxonomy."""
    text = raw.strip().lower().replace("-", "_").replace(" ", "_")
    if text in CAUSE_CATEGORIES:
        return text
    for keyword, category in _CATEGORY_KEYWORDS:
        if keyword in text:
            return category
    return "unknown"


def utcnow() -> datetime:
    return datetime.now(UTC)


# --- Failure injection (generators admin API + chaos orchestrator) ----------


class FailureMode(StrEnum):
    NONE = "none"
    ERRORS = "errors"
    SLOW = "slow"
    LEAK = "leak"
    CPU = "cpu"


class FailureSpec(BaseModel):
    mode: FailureMode = FailureMode.NONE
    rate: float = Field(0.5, ge=0.0, le=1.0)      # for mode=errors
    latency_ms: int = Field(800, ge=0)           # for mode=slow
    leak_mb: float = Field(2.0, ge=0)            # for mode=leak (per request)
    cpu_ms: int = Field(150, ge=0)               # for mode=cpu (per request)


# --- Anomalies ---------------------------------------------------------------


class AnomalyInfo(BaseModel):
    service: str = ""
    metric_name: str
    observed: float
    baseline: float
    z_score: float = 0.0
    direction: Literal["up", "down"] = "up"
    timestamp: datetime | None = None


class AnalyzeRequest(BaseModel):
    service: str
    trigger: Literal["anomaly", "chat", "manual", "benchmark"] = "anomaly"
    anomalies: list[AnomalyInfo] = []
    window_minutes: int = Field(15, ge=5, le=120)
    persist: bool = True


# --- Evidence & incidents ----------------------------------------------------


class Evidence(BaseModel):
    type: Literal["log_template", "span", "metric", "deploy_event", "anomaly"]
    ref: str            # stable id shown to the LLM, e.g. "E3"
    excerpt: str
    timestamp: datetime | None = None
    meta: dict[str, Any] = Field(default_factory=dict)


class PropagationStep(BaseModel):
    service: str
    effect: str


class ServiceStats(BaseModel):
    service: str
    requests: int = 0
    error_rate: float = 0.0
    p95_ms: float = 0.0
    memory_mb: float | None = None


class MetricsSnapshot(BaseModel):
    """Deterministic numbers filled from ClickHouse — never by the LLM."""

    window_start: datetime
    window_end: datetime
    target: ServiceStats
    target_baseline: ServiceStats
    neighbors: list[ServiceStats] = Field(default_factory=list)


class LLMResult(BaseModel):
    """The exact shape the LLM must return (validated with one retry)."""

    root_service: str = ""  # where the primary cause originates (may differ from target)
    root_cause: str
    cause_category: str
    propagation: list[PropagationStep] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    suggested_action: str = ""
    confidence: float = Field(0.5, ge=0.0, le=1.0)
    narrative: str = ""


class Incident(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex)
    created_at: datetime = Field(default_factory=utcnow)
    detected_at: datetime = Field(default_factory=utcnow)
    window_start: datetime = Field(default_factory=utcnow)
    window_end: datetime = Field(default_factory=utcnow)
    service: str
    root_service: str = ""
    status: Literal["open", "resolved"] = "open"
    root_cause: str = ""
    cause_category: str = "unknown"
    confidence: float = 0.0
    narrative: str = ""
    propagation: list[PropagationStep] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    metrics: MetricsSnapshot | None = None
    suggested_action: str = ""
    postmortem: str = ""
    trigger: str = "anomaly"
    prompt_version: str = ""
    model: str = ""
    latency_ms: int = 0

    def to_db_row(self) -> dict:
        return {
            "id": self.id,
            "created_at": self.created_at,
            "detected_at": self.detected_at,
            "window_start": self.window_start,
            "window_end": self.window_end,
            "service": self.service,
            "root_service": self.root_service,
            "status": self.status,
            "root_cause": self.root_cause,
            "cause_category": self.cause_category,
            "confidence": self.confidence,
            "narrative": self.narrative,
            "propagation_json": json.dumps(
                [step.model_dump(mode="json") for step in self.propagation]
            ),
            "evidence_json": json.dumps([ev.model_dump(mode="json") for ev in self.evidence]),
            "metrics_json": (
                json.dumps(self.metrics.model_dump(mode="json")) if self.metrics else "{}"
            ),
            "suggested_action": self.suggested_action,
            "postmortem": self.postmortem,
            "trigger": self.trigger,
            "prompt_version": self.prompt_version,
            "model": self.model,
            "latency_ms": self.latency_ms,
        }

    @classmethod
    def from_db_row(cls, row: dict) -> Incident:
        metrics_raw = row.get("metrics_json") or "{}"
        propagation_raw = row.get("propagation_json") or "[]"
        evidence_raw = row.get("evidence_json") or "[]"
        return cls(
            id=row["id"],
            created_at=row["created_at"],
            detected_at=row["detected_at"],
            window_start=row["window_start"],
            window_end=row["window_end"],
            service=row["service"],
            root_service=row.get("root_service", "") or row["service"],
            status=row.get("status", "open"),
            root_cause=row.get("root_cause", ""),
            cause_category=row.get("cause_category", "unknown"),
            confidence=float(row.get("confidence", 0.0)),
            narrative=row.get("narrative", ""),
            propagation=[PropagationStep(**p) for p in json.loads(propagation_raw)],
            evidence=[Evidence(**e) for e in json.loads(evidence_raw)],
            metrics=MetricsSnapshot(**json.loads(metrics_raw)) if metrics_raw != "{}" else None,
            suggested_action=row.get("suggested_action", ""),
            postmortem=row.get("postmortem", ""),
            trigger=row.get("trigger", "anomaly"),
            prompt_version=row.get("prompt_version", ""),
            model=row.get("model", ""),
            latency_ms=int(row.get("latency_ms", 0)),
        )


# --- Chat --------------------------------------------------------------------


class ChatRequest(BaseModel):
    message: str


class ChatResponse(BaseModel):
    answer: str
    incident_id: str | None = None
    service: str | None = None


# --- Chaos scenarios -----------------------------------------------------------


class InjectionSpec(BaseModel):
    type: Literal[
        "errors", "slow", "leak", "cpu", "netlat", "bad_deploy"
    ]
    target: str                                  # affected service
    rate: float = 0.8
    latency_ms: int = 800
    leak_mb: float = 4.0
    cpu_ms: int = 150
    duration_min: int = 10
    proxy: str | None = None                     # toxiproxy name, for netlat


class ScenarioExpected(BaseModel):
    root_service: str
    cause_category: str
    propagation_contains: list[str] = Field(default_factory=list)
    notes: str = ""


class ScenarioDef(BaseModel):
    name: str
    title: str = ""
    injection: InjectionSpec
    expected: ScenarioExpected
    notes: str = ""


def load_scenario(data: dict) -> ScenarioDef:
    """Parse and validate a scenario dict (from YAML)."""
    return ScenarioDef(**data)
