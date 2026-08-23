"""ClickHouse queries feeding the RCA context.

Query functions return plain data structures; the context builder turns
them into prompt sections and evidence records. Keeping queries here (and
side-effect free) makes the whole evidence pipeline unit-testable with fakes.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from rca_common import ch
from rca_common.drainx import TemplateMinerFacade

_ERROR_TEMPLATE_LIMIT = 8
_RAW_BODY_SAMPLE = 300


def error_template_groups(
    service: str, window_start: datetime, window_end: datetime
) -> list[dict]:
    """Top error log templates for the service in the window.

    Groups raw bodies through template ids written by the ingestion worker;
    any logs lacking a template id are clustered on the fly with a local
    (non-persistent) Drain3 facade, so analysis works even against partially
    processed data.
    """
    rows = ch.query_rows(
        """
        SELECT body, template_id, timestamp
        FROM logs
        WHERE severity = 'ERROR'
          AND service = {service:String}
          AND timestamp >= {window_start:DateTime64(3)}
          AND timestamp <= {window_end:DateTime64(3)}
        ORDER BY timestamp DESC
        LIMIT {limit:UInt32}
        """,
        {
            "service": service,
            "window_start": window_start,
            "window_end": window_end,
            "limit": _RAW_BODY_SAMPLE,
        },
    )
    if not rows:
        return []

    miner = TemplateMinerFacade()
    groups: dict[str, dict] = {}
    for row in rows:
        template_id = row["template_id"] or ""
        if template_id:
            template = ""  # text resolved from log_templates below
        else:
            template_id, template = miner.add(row["body"])
        group = groups.setdefault(
            template_id,
            {"template_id": template_id, "template": template, "count": 0,
             "sample": row["body"], "last_seen": row["timestamp"]},
        )
        group["count"] += 1
        if not group["template"]:
            group["template"] = template

    # Resolve template texts for ids that came from the worker.
    unresolved = [g["template_id"] for g in groups.values() if not g["template"]]
    if unresolved:
        template_rows = ch.query_rows(
            """
            SELECT template_id, template
            FROM log_templates
            WHERE service = {service:String} AND template_id IN {ids:Array(String)}
            """,
            {"service": service, "ids": unresolved},
        )
        by_id = {row["template_id"]: row["template"] for row in template_rows}
        for group in groups.values():
            if not group["template"]:
                group["template"] = by_id.get(group["template_id"], group["sample"][:200])

    ranked = sorted(groups.values(), key=lambda g: g["count"], reverse=True)
    return ranked[:_ERROR_TEMPLATE_LIMIT]


def worst_traces(
    service: str, window_start: datetime, window_end: datetime, limit: int = 5
) -> list[dict]:
    """Traces through this service ranked by total duration, with full span lists."""
    trace_rows = ch.query_rows(
        """
        SELECT
            trace_id,
            sum(duration_ms) AS total_ms,
            count() AS spans_count,
            countIf(status_code = 'ERROR') AS error_spans
        FROM spans
        WHERE service = {service:String}
          AND timestamp >= {window_start:DateTime64(3)}
          AND timestamp <= {window_end:DateTime64(3)}
        GROUP BY trace_id
        ORDER BY total_ms DESC
        LIMIT {limit:UInt32}
        """,
        {
            "service": service,
            "window_start": window_start,
            "window_end": window_end,
            "limit": limit,
        },
    )
    if not trace_rows:
        return []
    trace_ids = [row["trace_id"] for row in trace_rows]
    span_rows = ch.query_rows(
        """
        SELECT service, trace_id, span_name, duration_ms, status_code, timestamp
        FROM spans
        WHERE trace_id IN {ids:Array(String)}
        ORDER BY timestamp ASC
        LIMIT 200
        """,
        {"ids": trace_ids},
    )
    spans_by_trace: dict[str, list[dict]] = {}
    for span in span_rows:
        spans_by_trace.setdefault(span["trace_id"], []).append(span)
    for row in trace_rows:
        row["spans"] = spans_by_trace.get(row["trace_id"], [])[:30]
    return trace_rows


def service_stats(
    service: str, window_start: datetime, window_end: datetime
) -> dict:
    """Aggregate stats for one service over a window (spans + memory)."""
    span_stats = ch.query_rows(
        """
        SELECT
            count() AS requests,
            countIf(status_code = 'ERROR') AS errors,
            quantile(0.95)(duration_ms) AS p95_ms
        FROM spans
        WHERE service = {service:String}
          AND timestamp >= {window_start:DateTime64(3)}
          AND timestamp <= {window_end:DateTime64(3)}
        """,
        {"service": service, "window_start": window_start, "window_end": window_end},
    )
    memory = ch.query_scalar(
        """
        SELECT avg(value / 1048576)
        FROM metrics
        WHERE service = {service:String}
          AND metric_name = 'process.memory.rss'
          AND timestamp >= {window_start:DateTime64(3)}
          AND timestamp <= {window_end:DateTime64(3)}
        """,
        {"service": service, "window_start": window_start, "window_end": window_end},
    )
    row = span_stats[0] if span_stats else {"requests": 0, "errors": 0, "p95_ms": 0.0}
    requests = int(row["requests"] or 0)
    errors = int(row["errors"] or 0)
    return {
        "service": service,
        "requests": requests,
        "error_rate": (errors / requests) if requests else 0.0,
        "p95_ms": float(row["p95_ms"] or 0.0),
        "memory_mb": float(memory) if memory is not None else None,
    }


def deploy_events(service: str, until: datetime, limit: int = 3) -> list[dict]:
    return ch.query_rows(
        """
        SELECT timestamp, service, version, kind, description
        FROM deploy_events
        WHERE service = {service:String} AND timestamp <= {until:DateTime64(3)}
        ORDER BY timestamp DESC
        LIMIT {limit:UInt32}
        """,
        {"service": service, "until": until, "limit": limit},
    )


def find_incident_near(
    service: str, when: datetime | None, tolerance_minutes: int = 20
) -> dict | None:
    """The most recent incident for a service (optionally around a timestamp)."""
    params: dict = {"service": service, "tolerance": tolerance_minutes}
    where_extra = ""
    if when is not None:
        where_extra = "AND detected_at BETWEEN {when_from:DateTime64(3)} AND {when_to:DateTime64(3)}"
        params["when_from"] = when - timedelta(minutes=tolerance_minutes)
        params["when_to"] = when + timedelta(minutes=tolerance_minutes)
    rows = ch.query_rows(
        f"""
        SELECT *
        FROM incidents
        WHERE service = {{service:String}} {where_extra}
        ORDER BY detected_at DESC
        LIMIT 1
        """,
        params,
    )
    return rows[0] if rows else None


def latest_incident(limit: int = 1) -> dict | None:
    rows = ch.query_rows(
        "SELECT * FROM incidents ORDER BY detected_at DESC LIMIT {limit:UInt32}",
        {"limit": limit},
    )
    return rows[0] if rows else None
