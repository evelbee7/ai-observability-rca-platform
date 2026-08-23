"""OTLP protobuf decoding: Kafka payloads -> ClickHouse row dicts.

The OpenTelemetry Collector exports OTLP-protobuf messages to Kafka topics
(``encoding: otlp_proto``); these helpers turn them into plain dicts ready
for ``client.insert()``.

Every row carries a deterministic ``record_hash`` computed from its identity
fields, which combined with ReplacingMergeTree makes consumer replays
idempotent.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

# --- generic helpers ---------------------------------------------------------


def _attrs(kv_list) -> dict[str, str]:
    """Flatten repeated KeyValue into a string map (ClickHouse Map type)."""
    out: dict[str, str] = {}
    for kv in kv_list:
        which = kv.value.WhichOneof("value")
        if which == "string_value":
            out[kv.key] = kv.value.string_value
        elif which == "int_value":
            out[kv.key] = str(kv.value.int_value)
        elif which == "double_value":
            out[kv.key] = repr(kv.value.double_value)
        elif which == "bool_value":
            out[kv.key] = str(kv.value.bool_value)
        else:
            out[kv.key] = ""
    return out


def _service_name(resource) -> str:
    for kv in resource.attributes:
        if kv.key == "service.name" and kv.value.string_value:
            return kv.value.string_value
    return "unknown"


def _ts(nano: int) -> datetime:
    if nano <= 0:
        return datetime.now(UTC)
    return datetime.fromtimestamp(nano / 1e9, tz=UTC)


def _record_hash(payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha1(canonical.encode("utf-8")).hexdigest()[:40]


_SEVERITY_LEVELS = ("TRACE", "DEBUG", "INFO", "WARN", "ERROR", "FATAL")


def _severity(text: str, number: int) -> str:
    if text:
        upper = text.strip().upper()
        if upper in _SEVERITY_LEVELS:
            return "WARN" if upper == "FATAL" or upper == "WARNING" else upper
    # OTel severity number bands: 1-4 TRACE, 5-8 DEBUG, 9-12 INFO, 13-16 WARN,
    # 17-24 ERROR/FATAL.
    if number >= 17:
        return "ERROR"
    if number >= 13:
        return "WARN"
    if number >= 9:
        return "INFO"
    if number >= 5:
        return "DEBUG"
    return "INFO"


def _body_to_str(body) -> str:
    which = body.WhichOneof("value")
    if which == "string_value":
        return body.string_value
    if which == "int_value":
        return str(body.int_value)
    if which == "double_value":
        return repr(body.double_value)
    if which == "bool_value":
        return str(body.bool_value)
    return ""


# --- logs ----------------------------------------------------------------------


def decode_logs(payload: bytes) -> list[dict]:
    from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import (
        ExportLogsServiceRequest,
    )

    request = ExportLogsServiceRequest.FromString(payload)
    rows: list[dict] = []
    for resource_logs in request.resource_logs:
        service = _service_name(resource_logs.resource)
        for scope_logs in resource_logs.scope_logs:
            for record in scope_logs.log_records:
                row = {
                    "timestamp": _ts(record.time_unix_nano or record.observed_time_unix_nano),
                    "service": service,
                    "severity": _severity(record.severity_text, record.severity_number),
                    "trace_id": record.trace_id.hex(),
                    "span_id": record.span_id.hex(),
                    "body": _body_to_str(record.body),
                    "template_id": "",  # filled by the logs worker (Drain3)
                    "attributes": _attrs(record.attributes),
                }
                row["record_hash"] = _record_hash(row)
                rows.append(row)
    return rows


# --- metrics -------------------------------------------------------------------


def _dp_value(dp) -> float:
    if dp.HasField("as_double"):
        return dp.as_double
    return float(dp.as_int)


def histogram_quantile(dp, q: float) -> float | None:
    """Approximate quantile from an OTLP explicit-bucket histogram."""
    bounds = list(dp.explicit_bounds)
    counts = list(dp.bucket_counts)
    total = dp.count
    if not bounds or total == 0:
        return None
    target = q * total
    cumulative = 0
    for i, bound in enumerate(bounds):
        bucket = counts[i] if i < len(counts) else 0
        cumulative += bucket
        if cumulative >= target and bucket > 0:
            lower = bounds[i - 1] if i > 0 else 0.0
            rank_in_bucket = target - (cumulative - bucket)
            fraction = rank_in_bucket / bucket
            return lower + (bound - lower) * fraction
    # Target fell into the overflow bucket (above the last bound).
    return bounds[-1]


def decode_metrics(payload: bytes) -> list[dict]:
    from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import (
        ExportMetricsServiceRequest,
    )

    request = ExportMetricsServiceRequest.FromString(payload)
    rows: list[dict] = []

    def row(timestamp, service, name, value, labels) -> dict:
        base = {
            "timestamp": timestamp,
            "service": service,
            "metric_name": name,
            "value": float(value),
            "labels": labels,
        }
        base["record_hash"] = _record_hash(base)
        return base

    for resource_metrics in request.resource_metrics:
        service = _service_name(resource_metrics.resource)
        for scope_metrics in resource_metrics.scope_metrics:
            for metric in scope_metrics.metrics:
                kind = metric.WhichOneof("data")
                if kind in ("gauge", "sum"):
                    for dp in getattr(metric, kind).data_points:
                        rows.append(
                            row(
                                _ts(dp.time_unix_nano),
                                service,
                                metric.name,
                                _dp_value(dp),
                                _attrs(dp.attributes),
                            )
                        )
                elif kind == "histogram":
                    for dp in metric.histogram.data_points:
                        timestamp = _ts(dp.time_unix_nano)
                        labels = _attrs(dp.attributes)
                        rows.append(row(timestamp, service, f"{metric.name}_count", dp.count, labels))
                        if dp.HasField("sum"):
                            rows.append(row(timestamp, service, f"{metric.name}_sum", dp.sum, labels))
                        p95 = histogram_quantile(dp, 0.95)
                        if p95 is not None:
                            rows.append(row(timestamp, service, f"{metric.name}_p95", p95, labels))
    return rows


# --- traces ----------------------------------------------------------------------


_STATUS_NAMES = {0: "UNSET", 1: "OK", 2: "ERROR"}


def decode_traces(payload: bytes) -> list[dict]:
    from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
        ExportTraceServiceRequest,
    )

    request = ExportTraceServiceRequest.FromString(payload)
    rows: list[dict] = []
    for resource_spans in request.resource_spans:
        service = _service_name(resource_spans.resource)
        for scope_spans in resource_spans.scope_spans:
            for span in scope_spans.spans:
                duration_ms = (span.end_time_unix_nano - span.start_time_unix_nano) / 1e6
                row = {
                    "timestamp": _ts(span.start_time_unix_nano),
                    "service": service,
                    "trace_id": span.trace_id.hex(),
                    "span_id": span.span_id.hex(),
                    "parent_span_id": span.parent_span_id.hex(),
                    "span_name": span.name,
                    "duration_ms": max(duration_ms, 0.0),
                    "status_code": _STATUS_NAMES.get(span.status.code, "UNSET"),
                    "attributes": _attrs(span.attributes),
                }
                row["record_hash"] = _record_hash(row)
                rows.append(row)
    return rows
