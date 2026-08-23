"""Context assembly: telemetry data -> prompt text + evidence registry.

Every fact the LLM may cite becomes an ``Evidence`` record with a stable ref
(``E1``, ``E2``, ...). The prompt shows the same refs inline, and the engine
only accepts ``evidence_ids`` that exist in this registry — fabricated
evidence cannot reach an incident by construction.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app import repo
from rca_common import graph
from rca_common.budget import Section, fit_sections
from rca_common.schemas import Evidence, MetricsSnapshot, ServiceStats


@dataclass
class ContextBundle:
    text: str
    evidence: list[Evidence] = field(default_factory=list)
    used_tokens: int = 0
    truncated_sections: list[str] = field(default_factory=list)

    def evidence_by_ref(self) -> dict[str, Evidence]:
        return {ev.ref: ev for ev in self.evidence}


class _EvidenceBuilder:
    def __init__(self) -> None:
        self._items: list[Evidence] = []

    def add(self, ev_type: str, excerpt: str, timestamp: datetime | None = None, **meta) -> str:
        ref = f"E{len(self._items) + 1}"
        self._items.append(
            Evidence(type=ev_type, ref=ref, excerpt=excerpt.strip(), timestamp=timestamp, meta=meta)
        )
        return ref

    @property
    def items(self) -> list[Evidence]:
        return self._items


def build_context(
    service: str,
    window_start: datetime,
    window_end: datetime,
    anomalies: list,
    stats_window: MetricsSnapshot,
    budget: int,
) -> ContextBundle:
    """Gather telemetry sections and pack them into the prompt."""
    ev = _EvidenceBuilder()
    sections: list[Section] = []

    # --- 1. Analysis request + detector anomalies (highest priority) -------
    lines = [
        f"Target service: {service}",
        f"Analysis window (UTC): {window_start.isoformat()} .. {window_end.isoformat()}",
    ]
    if anomalies:
        lines.append("Anomalies flagged by the statistical detector:")
        for anomaly in anomalies:
            ref = ev.add(
                "anomaly",
                (
                    f"{anomaly.service} {anomaly.metric_name}: observed={anomaly.observed:.2f} "
                    f"baseline={anomaly.baseline:.2f} z={anomaly.z_score:.2f}"
                ),
                timestamp=anomaly.timestamp,
            )
            lines.append(f"[{ref}] {ev.items[-1].excerpt}")
    else:
        lines.append("Anomalies: this analysis was requested manually / from chat.")
    sections.append(Section("analysis_request", priority=0, text="\n".join(lines),
                            header="## ANALYSIS REQUEST"))

    # --- 2. Deterministic service statistics (window vs baseline) ----------
    stats_lines = [format_stats_row(stats_window.target, "window"),
                   format_stats_row(stats_window.target_baseline, "baseline-before")]
    for neighbor in stats_window.neighbors:
        stats_lines.append(format_stats_row(neighbor, "window"))
    sections.append(
        Section(
            "service_statistics",
            priority=1,
            text=(
                "Numeric ground truth computed from ClickHouse (authoritative; "
                "cite these numbers, never your own):\n" + "\n".join(stats_lines)
            ),
            header="## SERVICE STATISTICS",
        )
    )

    # --- 3. Error log templates (Drain3 clusters) --------------------------
    template_lines = []
    try:
        groups = repo.error_template_groups(service, window_start, window_end)
    except Exception:  # noqa: BLE001 - analysis must survive partial storage issues
        groups = []
    for group in groups:
        ref = ev.add(
            "log_template",
            (
                f"service={service} count={group['count']} "
                f"template={group['template']!r} sample={group['sample'][:200]!r}"
            ),
            timestamp=group.get("last_seen"),
            template_id=group["template_id"],
            count=group["count"],
        )
        template_lines.append(
            f"[{ref}] count={group['count']} template: {group['template']}"
        )
    if template_lines:
        sections.append(
            Section(
                "error_templates",
                priority=2,
                text=(
                    "Clustered ERROR log templates for the target service in the "
                    "window (count = occurrences):\n" + "\n".join(template_lines)
                ),
                header="## ERROR LOG TEMPLATES",
            )
        )

    # --- 4. Worst traces with span breakdowns --------------------------------
    trace_lines = []
    try:
        traces = repo.worst_traces(service, window_start, window_end)
    except Exception:  # noqa: BLE001
        traces = []
    for trace in traces:
        trace_lines.append(
            f"trace {trace['trace_id'][:16]}.. total={trace['total_ms']:.0f}ms "
            f"spans={trace['spans_count']} error_spans={trace['error_spans']}"
        )
        for span in trace["spans"]:
            ref = ev.add(
                "span",
                (
                    f"trace={trace['trace_id'][:16]} service={span['service']} "
                    f"span={span['span_name']} duration_ms={span['duration_ms']:.0f} "
                    f"status={span['status_code']}"
                ),
                timestamp=span["timestamp"],
            )
            trace_lines.append(
                f"  [{ref}] {span['service']} {span['span_name']} "
                f"{span['duration_ms']:.0f}ms [{span['status_code']}]"
            )
    if trace_lines:
        sections.append(
            Section(
                "worst_traces",
                priority=3,
                text="Slowest / failing traces through the target service:\n" + "\n".join(trace_lines),
                header="## WORST TRACES",
            )
        )

    # --- 5. Recent changes ------------------------------------------------------
    change_lines = []
    try:
        events = repo.deploy_events(service, window_end)
    except Exception:  # noqa: BLE001
        events = []
    for event in events:
        ref = ev.add(
            "deploy_event",
            (
                f"service={event['service']} kind={event['kind']} version={event['version']} "
                f"description={event['description']}"
            ),
            timestamp=event["timestamp"],
        )
        change_lines.append(
            f"[{ref}] {event['timestamp'].isoformat()} {event['kind']} "
            f"{event['version']}: {event['description']}"
        )
    if change_lines:
        sections.append(
            Section(
                "recent_changes",
                priority=2,
                text="Recent changes to the target service (what changed before it broke?):\n"
                + "\n".join(change_lines),
                header="## RECENT CHANGES",
            )
        )

    # --- 6. Topology --------------------------------------------------------------
    topo = "; ".join(
        f"{name} -> {', '.join(deps) if deps else '(leaf)'}"
        for name, deps in graph.SERVICE_DEPS.items()
    )
    sections.append(
        Section(
            "topology",
            priority=4,
            text=f"Service call graph: {topo}",
            header="## TOPOLOGY",
        )
    )

    result = fit_sections(sections, budget)
    return ContextBundle(
        text=result.text,
        evidence=ev.items,
        used_tokens=result.used_tokens,
        truncated_sections=result.truncated_sections,
    )


def format_stats_row(stats: ServiceStats, label: str) -> str:
    memory = f"{stats.memory_mb:.0f}MB" if stats.memory_mb is not None else "n/a"
    return (
        f"{stats.service:12s} [{label:16s}] requests={stats.requests:6d} "
        f"error_rate={stats.error_rate:.3f} p95_ms={stats.p95_ms:.0f} memory={memory}"
    )


def build_snapshot(
    service: str, window_start: datetime, window_end: datetime, window_minutes: int
) -> MetricsSnapshot:
    """Deterministic numbers for the incident: window vs preceding baseline."""
    baseline_end = window_start
    baseline_start = window_start - timedelta(minutes=window_minutes)
    target = repo.service_stats(service, window_start, window_end)
    baseline = repo.service_stats(service, baseline_start, baseline_end)
    neighbors = []
    for neighbor in graph.neighborhood(service):
        if neighbor == service:
            continue
        neighbors.append(
            ServiceStats(**repo.service_stats(neighbor, window_start, window_end))
        )
    return MetricsSnapshot(
        window_start=window_start,
        window_end=window_end,
        target=ServiceStats(**target),
        target_baseline=ServiceStats(**baseline),
        neighbors=neighbors,
    )
