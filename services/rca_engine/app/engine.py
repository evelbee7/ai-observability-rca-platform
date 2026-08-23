"""RCA orchestration: telemetry -> curated context -> LLM -> incident.

The engine enforces the two central anti-hallucination guarantees:

1. Numbers come from ClickHouse (``build_snapshot``), never from the LLM.
2. Evidence is attached by id lookup in the context registry; ids the LLM
   invented (or mis-copied) are silently dropped, not guessed.

Every run — success or failure — is recorded in ``rca_runs`` with its prompt
version, model and latency, which is what makes honest prompt A/B comparison
possible in the benchmark.
"""

from __future__ import annotations

import logging
import time
import uuid
from datetime import timedelta

from pydantic import ValidationError

from app import context as context_mod
from app import prompts as prompts_mod
from app.postmortem import render_postmortem
from rca_common import ch
from rca_common.config import get_settings
from rca_common.llm import LLMClient
from rca_common.schemas import (
    AnalyzeRequest,
    Evidence,
    Incident,
    LLMResult,
    normalize_category,
    utcnow,
)

logger = logging.getLogger("rca-engine")


class NoSignalError(RuntimeError):
    """Raised when the analysis window contains nothing worth analysing."""


def analyze(request: AnalyzeRequest) -> Incident:
    settings = get_settings()
    window_end = utcnow()
    window_start = window_end - timedelta(minutes=request.window_minutes)

    snapshot = context_mod.build_snapshot(
        request.service, window_start, window_end, request.window_minutes
    )
    if snapshot.target.requests == 0 and not request.anomalies:
        raise NoSignalError(
            f"no telemetry for service '{request.service}' in the last "
            f"{request.window_minutes} minutes"
        )

    bundle = context_mod.build_context(
        request.service,
        window_start,
        window_end,
        request.anomalies,
        snapshot,
        budget=settings.rca_context_token_budget,
    )
    logger.info(
        "context built: %d evidence items, ~%d tokens, truncated=%s",
        len(bundle.evidence),
        bundle.used_tokens,
        bundle.truncated_sections or "none",
    )

    llm = LLMClient()
    system = prompts_mod.render_system()
    user = prompts_mod.render_user(bundle.text)

    started = time.perf_counter()
    run_error = ""
    incident: Incident | None = None
    try:
        payload = llm.chat_json(system, user)
        result = _validate_llm_result(llm, system, user, payload)
        latency_ms = int((time.perf_counter() - started) * 1000)
        incident = _assemble_incident(request, result, bundle.evidence_by_ref(),
                                      snapshot, window_start, window_end,
                                      latency_ms, llm.model)
    except Exception as exc:  # noqa: BLE001 - recorded in rca_runs, re-raised
        run_error = repr(exc)
        latency_ms = int((time.perf_counter() - started) * 1000)
        raise
    finally:
        if request.persist:
            _record_run(request, bundle, latency_ms, run_error,
                        incident.id if incident else "")

    if request.persist:
        ch.insert_rows("incidents", [incident.to_db_row()])
        logger.info("incident %s persisted (category=%s)", incident.id, incident.cause_category)
    return incident


def _validate_llm_result(
    llm: LLMClient, system: str, user: str, payload: dict
) -> LLMResult:
    """Validate the JSON payload against the schema; one corrective retry."""
    try:
        return LLMResult(**payload)
    except ValidationError as exc:
        error_summary = str(exc)[:400]
        logger.warning("LLM payload failed schema validation, retrying: %s", error_summary)
    feedback = (
        "\n\nIMPORTANT: your JSON did not match the required schema "
        f"(errors: {error_summary}). Respond again with the corrected JSON object only."
    )
    payload = llm.chat_json(system, user + feedback)
    return LLMResult(**payload)


def _assemble_incident(
    request: AnalyzeRequest,
    result: LLMResult,
    evidence_by_ref: dict[str, Evidence],
    snapshot,
    window_start,
    window_end,
    latency_ms: int,
    model: str,
) -> Incident:
    # Evidence is attached strictly by id — invented refs are dropped.
    valid_refs = [ref.strip() for ref in result.evidence_ids if ref.strip() in evidence_by_ref]
    dropped = [ref for ref in result.evidence_ids if ref.strip() not in evidence_by_ref]
    if dropped:
        logger.warning("dropping unknown evidence refs from LLM reply: %s", dropped)

    # Propagation entries must reference real services.
    known = set(graph_services())
    propagation = [step for step in result.propagation if step.service in known]
    if len(propagation) != len(result.propagation):
        logger.warning("dropped propagation steps naming unknown services")

    root_service = result.root_service.strip()
    if root_service not in known:
        if root_service:
            logger.warning(
                "LLM named unknown root_service %r; falling back to target", root_service
            )
        root_service = request.service

    incident = Incident(
        detected_at=utcnow(),
        window_start=window_start,
        window_end=window_end,
        service=request.service,
        root_service=root_service,
        root_cause=result.root_cause.strip(),
        cause_category=normalize_category(result.cause_category),
        confidence=max(0.0, min(1.0, float(result.confidence))),
        narrative=(result.narrative or result.root_cause).strip(),
        propagation=propagation,
        evidence=[evidence_by_ref[ref] for ref in valid_refs],
        metrics=snapshot,
        suggested_action=result.suggested_action.strip(),
        trigger=request.trigger,
        prompt_version=prompts_mod.PROMPT_VERSION,
        model=model,
        latency_ms=latency_ms,
    )
    incident.postmortem = render_postmortem(incident)
    return incident


def graph_services() -> list[str]:
    from rca_common.graph import KNOWN_SERVICES

    return KNOWN_SERVICES + ["traffic", "unknown"]


def _record_run(
    request: AnalyzeRequest,
    bundle,
    latency_ms: int,
    run_error: str,
    incident_id: str,
) -> None:
    from rca_common.schemas import utcnow as _utcnow

    try:
        ch.insert_rows(
            "rca_runs",
            [
                {
                    "id": uuid.uuid4().hex,
                    "started_at": _utcnow(),
                    "trigger": request.trigger,
                    "service": request.service,
                    "prompt_version": prompts_mod.PROMPT_VERSION,
                    "model": get_settings().llm_model,
                    "context_chars": len(bundle.text),
                    "context_tokens": bundle.used_tokens,
                    "latency_ms": latency_ms,
                    "success": 0 if run_error else 1,
                    "error": run_error[:1000],
                    "incident_id": incident_id,
                }
            ],
        )
    except Exception:  # noqa: BLE001 - audit logging must not break analysis
        logger.exception("failed to record rca_run")
