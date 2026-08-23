"""Read-model queries for the API service.

Everything the frontend renders comes from ClickHouse read models; the API
adds no business logic beyond shaping. Time-series endpoints return
``{points: [{minute, value}], metric}`` ready for Plotly.
"""

from __future__ import annotations

from datetime import datetime

from rca_common import ch
from rca_common.graph import KNOWN_SERVICES, SERVICE_DEPS
from rca_common.schemas import Incident

DEGRADED_ERROR_RATE = 0.05


def list_incidents(service: str | None = None, limit: int = 50) -> list[Incident]:
    where = "WHERE service = {service:String}" if service else ""
    params: dict = {"limit": limit}
    if service:
        params["service"] = service
    rows = ch.query_rows(
        f"""
        SELECT *
        FROM incidents
        {where}
        ORDER BY detected_at DESC
        LIMIT {{limit:UInt32}}
        """,
        params,
    )
    return [Incident.from_db_row(row) for row in rows]


def get_incident(incident_id: str) -> Incident | None:
    rows = ch.query_rows(
        "SELECT * FROM incidents WHERE id = {id:String} LIMIT 1", {"id": incident_id}
    )
    return Incident.from_db_row(rows[0]) if rows else None


def services_summary() -> list[dict]:
    summary = []
    for service in KNOWN_SERVICES:
        row = ch.query_rows(
            """
            SELECT
                count() AS requests,
                countIf(status_code = 'ERROR') AS errors,
                quantile(0.95)(duration_ms) AS p95_ms
            FROM spans
            WHERE service = {service:String}
              AND timestamp >= now() - INTERVAL 5 MINUTE
            """,
            {"service": service},
        )
        memory = ch.query_scalar(
            """
            SELECT avg(value / 1048576)
            FROM metrics
            WHERE service = {service:String}
              AND metric_name = 'process.memory.rss'
              AND timestamp >= now() - INTERVAL 5 MINUTE
            """,
            {"service": service},
        )
        stats = row[0] if row else {"requests": 0, "errors": 0, "p95_ms": 0.0}
        requests = int(stats["requests"] or 0)
        errors = int(stats["errors"] or 0)
        error_rate = errors / requests if requests else 0.0
        summary.append(
            {
                "service": service,
                "requests_5m": requests,
                "error_rate": error_rate,
                "p95_ms": float(stats["p95_ms"] or 0.0),
                "memory_mb": float(memory) if memory is not None else None,
                "status": "degraded" if error_rate >= DEGRADED_ERROR_RATE else "healthy",
            }
        )
    return summary


def timeseries(service: str, metric: str, minutes: int = 60) -> dict:
    params = {"service": service, "minutes": minutes}
    if metric == "latency":
        rows = ch.query_rows(
            """
            SELECT toStartOfMinute(timestamp) AS minute,
                   quantile(0.95)(duration_ms) AS value
            FROM spans
            WHERE service = {service:String}
              AND timestamp >= now() - INTERVAL {minutes:UInt32} MINUTE
            GROUP BY minute ORDER BY minute
            """,
            params,
        )
        unit = "ms"
    elif metric == "errors":
        rows = ch.query_rows(
            """
            SELECT toStartOfMinute(timestamp) AS minute,
                   countIf(status_code = 'ERROR') / count() AS value
            FROM spans
            WHERE service = {service:String}
              AND timestamp >= now() - INTERVAL {minutes:UInt32} MINUTE
            GROUP BY minute ORDER BY minute
            """,
            params,
        )
        unit = "ratio"
    elif metric == "requests":
        rows = ch.query_rows(
            """
            SELECT toStartOfMinute(timestamp) AS minute, count() AS value
            FROM spans
            WHERE service = {service:String}
              AND timestamp >= now() - INTERVAL {minutes:UInt32} MINUTE
            GROUP BY minute ORDER BY minute
            """,
            params,
        )
        unit = "req"
    elif metric == "memory":
        rows = ch.query_rows(
            """
            SELECT toStartOfMinute(timestamp) AS minute,
                   avg(value / 1048576) AS value
            FROM metrics
            WHERE service = {service:String}
              AND metric_name = 'process.memory.rss'
              AND timestamp >= now() - INTERVAL {minutes:UInt32} MINUTE
            GROUP BY minute ORDER BY minute
            """,
            params,
        )
        unit = "MB"
    else:
        raise ValueError(f"unknown metric: {metric}")

    points = [
        {"minute": _iso(row["minute"]), "value": float(row["value"] or 0.0)} for row in rows
    ]
    return {"service": service, "metric": metric, "unit": unit, "points": points}


def service_map() -> dict:
    """Edges inferred from real spans (caller span -> child span)."""
    rows = ch.query_rows(
        """
        SELECT
            parent.service AS caller,
            child.service AS callee,
            count() AS calls,
            countIf(child.status_code = 'ERROR') AS errors
        FROM spans AS child
        INNER JOIN spans AS parent
            ON child.trace_id = parent.trace_id
           AND child.parent_span_id = parent.span_id
        WHERE child.timestamp >= now() - INTERVAL 30 MINUTE
        GROUP BY caller, callee
        """,
        {},
    )
    if not rows:
        edges = [
            {"caller": caller, "callee": callee, "calls": 0, "errors": 0}
            for caller, targets in SERVICE_DEPS.items()
            for callee in targets
        ]
    else:
        edges = [
            {
                "caller": row["caller"],
                "callee": row["callee"],
                "calls": int(row["calls"]),
                "errors": int(row["errors"]),
            }
            for row in rows
            if row["caller"] != row["callee"]
        ]
    return {"nodes": services_summary(), "edges": edges}


def anomalies_list(limit: int = 100) -> list[dict]:
    rows = ch.query_rows(
        """
        SELECT timestamp, service, metric_name, observed, baseline, z_score, direction
        FROM anomalies
        ORDER BY timestamp DESC
        LIMIT {limit:UInt32}
        """,
        {"limit": limit},
    )
    for row in rows:
        row["timestamp"] = _iso(row["timestamp"])
    return rows


def _iso(value) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)
