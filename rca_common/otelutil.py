"""OpenTelemetry bootstrap for Python services: traces, metrics, OTLP logs.

Every generator service calls ``setup_telemetry()`` once at startup and gets:
- OTLP trace export (spans) with FastAPI/httpx auto-instrumentation,
- OTLP metric export (request counters, latency histogram, memory gauge),
- OTLP **log** export via a LoggingHandler — the third signal of the
  pipeline. Locally, logs additionally go to stdout as JSON lines carrying
  the current trace/span ids, so log records can be joined back to traces
  in ClickHouse and eyeballed with `docker compose logs`.
"""

from __future__ import annotations

import json
import logging
import sys
from typing import Any

_logger_provider = None  # set by setup_telemetry; used by configure_logging


def setup_telemetry(service_name: str, otlp_endpoint: str | None = None) -> None:
    """Configure global tracer/meter/log providers exporting OTLP over gRPC."""
    import os

    global _logger_provider

    from opentelemetry import metrics, trace
    from opentelemetry.exporter.otlp.proto.grpc._log_exporter import OTLPLogExporter
    from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
    from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.logging import LoggingInstrumentor
    from opentelemetry.sdk._logs import LoggerProvider
    from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    endpoint = otlp_endpoint or os.environ.get(
        "OTEL_EXPORTER_OTLP_ENDPOINT", "http://otel-collector:4317"
    )
    resource = Resource.create({"service.name": service_name})

    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, insecure=True))
    )
    trace.set_tracer_provider(tracer_provider)

    meter_provider = MeterProvider(
        resource=resource,
        metric_readers=[
            PeriodicExportingMetricReader(
                OTLPMetricExporter(endpoint=endpoint, insecure=True),
                export_interval_millis=10_000,
            )
        ],
    )
    metrics.set_meter_provider(meter_provider)

    _logger_provider = LoggerProvider(resource=resource)
    _logger_provider.add_log_record_processor(
        BatchLogRecordProcessor(OTLPLogExporter(endpoint=endpoint, insecure=True))
    )

    # Adds otelTraceID / otelSpanID / otelServiceName to every LogRecord.
    LoggingInstrumentor().set_logging_format()


def instrument_app(app: Any) -> None:
    """Auto-instrument a FastAPI app (server spans + http.server metrics)."""
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    FastAPIInstrumentor.instrument_app(app, excluded_urls="healthz,admin")


def instrument_http_client(client: Any) -> Any:
    """Instrument an httpx client so trace context propagates downstream."""
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

    HTTPXClientInstrumentor().instrument_client(client)
    return client


class JsonTraceFormatter(logging.Formatter):
    """JSON log lines carrying the active trace context when present."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key in ("otelTraceID", "otelSpanID", "otelServiceName"):
            value = getattr(record, key, None)
            if value:
                payload[key] = value
        extra = getattr(record, "context", None)
        if isinstance(extra, dict):
            payload.update(extra)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(service_name: str, level: str = "INFO") -> None:
    """Route logs to stdout (JSON) and, when telemetry was set up, to OTLP."""
    root = logging.getLogger()
    root.setLevel(level)
    handlers: list[logging.Handler] = [
        logging.StreamHandler(sys.stdout)  # formatter set below
    ]
    handlers[0].setFormatter(JsonTraceFormatter())

    if _logger_provider is not None:
        try:
            from opentelemetry.sdk._logs import LoggingHandler

            otlp_handler = LoggingHandler(level=level, logger_provider=_logger_provider)
            # A plain formatter makes the body "message + traceback"
            # (the stdlib Formatter appends exc_info automatically), so
            # stack traces survive into ClickHouse — they are prime evidence.
            otlp_handler.setFormatter(logging.Formatter("%(message)s"))
            handlers.append(otlp_handler)
        except Exception:  # noqa: BLE001 - logs must flow even if OTLP breaks
            pass

    root.handlers = handlers
    logging.getLogger(service_name).info(
        "logging configured",
        extra={"context": {"service": service_name, "otlp_logs": _logger_provider is not None}},
    )


def build_business_metrics(service_name: str) -> dict[str, Any]:
    """Create the shared business metric instruments for a generator service.

    Returns a dict with an ``observe_request(duration_ms, ok)`` callable, a
    ``observe_memory(mb)`` recorder and the underlying instruments.
    """
    from opentelemetry import metrics

    meter = metrics.get_meter(f"{service_name}.business")

    requests = meter.create_counter(
        f"{service_name}.requests", unit="1", description="Processed business requests"
    )
    errors = meter.create_counter(
        f"{service_name}.request_errors", unit="1", description="Failed business requests"
    )
    duration = meter.create_histogram(
        f"{service_name}.request_duration",
        unit="ms",
        description="End-to-end business request duration",
    )
    memory = meter.create_observable_gauge(
        "process.memory.rss",
        unit="By",
        description="Resident memory of the service process",
        callbacks=[_memory_callback],
    )
    # Touch the gauge so it is registered even before the first observation.
    _ = memory

    def observe_request(duration_ms: float, ok: bool) -> None:
        requests.add(1)
        duration.record(duration_ms)
        if not ok:
            errors.add(1)

    return {
        "meter": meter,
        "requests": requests,
        "errors": errors,
        "duration": duration,
        "observe_request": observe_request,
    }


def _memory_callback(options):  # noqa: ANN001 - otel callback signature
    try:
        import psutil
        from opentelemetry.metrics import Observation

        yield Observation(psutil.Process().memory_info().rss)
    except Exception:  # noqa: BLE001 - memory telemetry must never crash a request
        return
