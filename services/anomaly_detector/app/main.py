"""Anomaly detector service: polling loop + RCA triggering.

Every ``DETECTOR_INTERVAL_S`` seconds the detector aggregates the last 20
minutes of telemetry per service, runs statistical checks and — when
anomalies fire and no recent incident exists for that service (debounce) —
asks the RCA engine to investigate.

Deliberately deterministic: detection is math, not LLM. The LLM is only
invoked downstream, to explain and connect what the math has flagged.
"""

from __future__ import annotations

import logging
import time
from datetime import UTC

import httpx

from rca_common import ch
from rca_common.config import get_settings
from rca_common.detection import evaluate_service
from rca_common.graph import KNOWN_SERVICES
from rca_common.schemas import AnalyzeRequest, AnomalyInfo

logger = logging.getLogger("anomaly-detector")

LOOKBACK_MINUTES = 20


def fetch_minute_rows(service: str) -> list[dict]:
    """Per-minute aggregates: requests/errors/p95 from spans + memory from metrics."""
    span_rows = ch.query_rows(
        """
        SELECT
            toStartOfMinute(timestamp) AS minute,
            count() AS requests,
            countIf(status_code = 'ERROR') AS errors,
            quantile(0.95)(duration_ms) AS p95_ms
        FROM spans
        WHERE service = {service:String}
          AND timestamp >= now() - INTERVAL {lookback:UInt32} MINUTE
        GROUP BY minute
        ORDER BY minute
        """,
        {"service": service, "lookback": LOOKBACK_MINUTES},
    )
    memory_rows = ch.query_rows(
        """
        SELECT
            toStartOfMinute(timestamp) AS minute,
            avg(value / 1048576) AS memory_mb
        FROM metrics
        WHERE service = {service:String}
          AND metric_name = 'process.memory.rss'
          AND timestamp >= now() - INTERVAL {lookback:UInt32} MINUTE
        GROUP BY minute
        ORDER BY minute
        """,
        {"service": service, "lookback": LOOKBACK_MINUTES},
    )
    memory_by_minute = {str(row["minute"]): float(row["memory_mb"]) for row in memory_rows}
    for row in span_rows:
        row["memory_mb"] = memory_by_minute.get(str(row["minute"]), 0.0)
    return span_rows


def persist_anomalies(anomalies: list[AnomalyInfo]) -> None:
    from datetime import datetime

    rows = [
        {
            "timestamp": info.timestamp or datetime.now(UTC),
            "service": info.service,
            "metric_name": info.metric_name,
            "observed": info.observed,
            "baseline": info.baseline,
            "z_score": info.z_score,
            "direction": info.direction,
        }
        for info in anomalies
    ]
    ch.insert_rows("anomalies", rows)


def recently_incidented(service: str, cooldown_s: int) -> bool:
    count = ch.query_scalar(
        """
        SELECT count()
        FROM incidents
        WHERE service = {service:String}
          AND detected_at >= now() - INTERVAL {cooldown:UInt32} SECOND
        """,
        {"service": service, "cooldown": cooldown_s},
    )
    return bool(count)


def trigger_rca(service: str, anomalies: list[AnomalyInfo], client: httpx.Client) -> bool:
    settings = get_settings()
    request = AnalyzeRequest(
        service=service, trigger="anomaly", anomalies=anomalies, window_minutes=15
    )
    try:
        response = client.post(
            f"{settings.rca_engine_url}/analyze", json=request.model_dump(mode="json")
        )
        response.raise_for_status()
        body = response.json()
        logger.info(
            "RCA triggered for %s -> incident %s",
            service,
            body.get("incident_id", "-"),
        )
        return True
    except httpx.HTTPError as exc:
        logger.error("failed to trigger RCA for %s: %r", service, exc)
        return False


def run_cycle(client: httpx.Client) -> None:
    settings = get_settings()
    for service in KNOWN_SERVICES:
        minute_rows = fetch_minute_rows(service)
        if not minute_rows:
            continue
        anomalies = evaluate_service(
            service,
            minute_rows,
            z_threshold=settings.detector_z_threshold,
            min_samples=settings.detector_min_samples,
            error_rate_jump=settings.detector_error_rate_jump,
            error_rate_abs=settings.detector_error_rate_abs,
        )
        if not anomalies:
            continue
        logger.info(
            "anomalies detected for %s: %s",
            service,
            [a.metric_name for a in anomalies],
        )
        persist_anomalies(anomalies)
        if recently_incidented(service, settings.detector_incident_cooldown_s):
            logger.info("debounced: %s already has a recent incident", service)
            continue
        trigger_rca(service, anomalies, client)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    settings = get_settings()
    logger.info(
        "anomaly detector started (interval=%ss, z>%.1f)",
        settings.detector_interval_s,
        settings.detector_z_threshold,
    )
    with httpx.Client(timeout=httpx.Timeout(300.0)) as client:
        while True:
            started = time.monotonic()
            try:
                run_cycle(client)
            except Exception:  # noqa: BLE001 - the loop must survive bad cycles
                logger.exception("detector cycle failed")
            elapsed = time.monotonic() - started
            time.sleep(max(settings.detector_interval_s - elapsed, 1.0))


if __name__ == "__main__":
    main()
