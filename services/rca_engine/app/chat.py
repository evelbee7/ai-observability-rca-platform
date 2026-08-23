"""Chat interface: natural-language incident questions.

Resolution order:
1. Parse the message for known service names and a wall-clock time.
2. Look for an existing incident matching (service, time) — answering from
   stored incidents is free and consistent.
3. Otherwise run a fresh RCA analysis (trigger="chat") for that service.

The chat never invents facts: answers are assembled from incident fields,
and fresh analysis goes through the same evidence pipeline as automatic ones.
"""

from __future__ import annotations

import logging

from app import repo
from app.engine import NoSignalError, analyze
from rca_common import graph
from rca_common.chatparse import parse_query
from rca_common.schemas import AnalyzeRequest, ChatResponse

logger = logging.getLogger("rca-chat")


def answer(message: str) -> ChatResponse:
    parsed = parse_query(message)
    services = parsed["services"]

    if not services:
        latest = repo.latest_incident()
        if latest:
            return ChatResponse(
                answer=(
                    "I can answer questions about these services: "
                    f"{', '.join(graph.KNOWN_SERVICES)}.\n"
                    f"The most recent incident: {format_incident_brief(latest)}"
                ),
                incident_id=latest.get("id"),
                service=latest.get("service"),
            )
        return ChatResponse(
            answer=(
                "No incidents recorded yet. Ask me things like "
                "'what happened to payment at 14:32?' "
                f"(known services: {', '.join(graph.KNOWN_SERVICES)})."
            )
        )

    service = services[0]
    incident_row = repo.find_incident_near(service, parsed["when"])
    if incident_row:
        return ChatResponse(
            answer=format_incident_answer(incident_row),
            incident_id=incident_row.get("id"),
            service=service,
        )

    window = parsed["minutes_window"] or 15
    request = AnalyzeRequest(service=service, trigger="chat", window_minutes=window)
    try:
        incident = analyze(request)
    except NoSignalError as exc:
        return ChatResponse(answer=f"No telemetry signal for {service}: {exc}", service=service)
    except Exception:  # noqa: BLE001 - surface a readable error, not a traceback
        logger.exception("chat-triggered analysis failed")
        return ChatResponse(
            answer=(
                f"Could not complete the analysis for {service} "
                "(the LLM backend may still be starting — check `make doctor`)."
            ),
            service=service,
        )
    return ChatResponse(
        answer=incident.narrative or incident.root_cause,
        incident_id=incident.id,
        service=service,
    )


def _field(row: dict, key: str, default: str = "") -> str:
    return str(row.get(key) or default)


def format_incident_brief(row: dict) -> str:
    return (
        f"[{_field(row, 'service')}] {_field(row, 'cause_category')} at "
        f"{_field(row, 'detected_at', '?')[:19]} — {_field(row, 'root_cause')[:200]}"
    )


def format_incident_answer(row: dict) -> str:
    lines = [
        f"Incident for **{_field(row, 'service')}** "
        f"(category: {_field(row, 'cause_category', 'unknown')}):",
        _field(row, "root_cause", "(no root cause recorded)"),
    ]
    narrative = row.get("narrative")
    if narrative:
        lines.append("")
        lines.append(str(narrative))
    action = row.get("suggested_action")
    if action:
        lines.append("")
        lines.append(f"Suggested action: {action}")
    return "\n".join(lines)
