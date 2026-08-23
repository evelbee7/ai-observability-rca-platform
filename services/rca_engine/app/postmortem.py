"""Postmortem generation: incident -> markdown report (Google SRE style)."""

from __future__ import annotations

from rca_common.schemas import Incident


def render_postmortem(incident: Incident) -> str:
    metrics = incident.metrics
    impact_lines: list[str] = []
    if metrics:
        t, b = metrics.target, metrics.target_baseline
        impact_lines = [
            f"- Requests in window: **{t.requests}** (baseline: {b.requests})",
            f"- Error rate: **{t.error_rate:.1%}** (baseline: {b.error_rate:.1%})",
            f"- p95 latency: **{t.p95_ms:.0f} ms** (baseline: {b.p95_ms:.0f} ms)",
        ]
        if t.memory_mb is not None and b.memory_mb is not None:
            impact_lines.append(
                f"- Memory RSS: **{t.memory_mb:.0f} MB** (baseline: {b.memory_mb:.0f} MB)"
            )
        for neighbor in metrics.neighbors:
            impact_lines.append(
                f"- Neighbour {neighbor.service}: error_rate={neighbor.error_rate:.1%}, "
                f"p95={neighbor.p95_ms:.0f} ms"
            )

    propagation_lines = [
        f"1. **{step.service}** — {step.effect}" for step in incident.propagation
    ] or ["_No propagation recorded._"]

    evidence_lines = [
        f"- `{ev.ref}` ({ev.type}) {ev.excerpt}" for ev in incident.evidence
    ] or ["_No evidence attached._"]

    return f"""# Incident postmortem: {incident.service}

**Generated:** {incident.created_at.isoformat()} · **Status:** {incident.status}
**Detected:** {incident.detected_at.isoformat()} · **Window:** {incident.window_start.isoformat()} — {incident.window_end.isoformat()}
**Root service:** {incident.root_service or incident.service}

## Summary

{incident.narrative or incident.root_cause}

## Root cause

{incident.root_cause}

**Category:** `{incident.cause_category}` · **Confidence (LLM):** {incident.confidence:.0%}

## Impact

""" + "\n".join(impact_lines) + """

## How it propagated

""" + "\n".join(propagation_lines) + """

## Evidence

""" + "\n".join(evidence_lines) + f"""

## Recommended action

{incident.suggested_action or "_No action proposed._"}

> The action above is a **proposal for a human operator**. Nothing is applied
> automatically by the platform.

---
_Analysis metadata: model=`{incident.model}`, prompt=`{incident.prompt_version}`, latency={incident.latency_ms} ms, trigger={incident.trigger}._
"""
