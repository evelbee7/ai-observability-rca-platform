"""Synthetic load generator: a steady stream of checkout requests.

Run with::

    python -m traffic

Emits a root span per checkout so every request is traceable end-to-end.
Failures here are *expected* during chaos scenarios — they are counted and
logged at a low rate, never crash the loop.
"""

from __future__ import annotations

import asyncio
import logging
import random
import uuid

import httpx

from rca_common import otelutil
from rca_common.config import get_settings

logger = logging.getLogger("traffic")

_stats: dict[str, int] = {"sent": 0, "failed": 0}


async def main() -> None:
    settings = get_settings()
    otelutil.setup_telemetry("traffic")
    otelutil.configure_logging("traffic")

    from opentelemetry import trace

    tracer = trace.get_tracer("traffic.checkout")

    client = otelutil.instrument_http_client(
        httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=5.0))
    )
    interval = 1.0 / max(settings.traffic_rps, 0.1)

    logger.info(
        "traffic generator started",
        extra={"context": {"target": settings.order_url, "rps": settings.traffic_rps}},
    )
    while True:
        asyncio.create_task(_checkout(tracer, client, settings.order_url))
        _stats["sent"] += 1
        # Jitter so the traffic is organic rather than a perfect metronome.
        sleep = interval + random.uniform(-interval / 4, interval / 4)
        await asyncio.sleep(max(sleep, 0.01))
        if _stats["sent"] % 100 == 0:
            logger.info("traffic progress", extra={"context": dict(_stats)})


async def _checkout(tracer, client: httpx.AsyncClient, order_url: str) -> None:
    order_id = uuid.uuid4().hex[:12]
    with tracer.start_as_current_span("checkout") as span:
        span.set_attribute("order.id", order_id)
        try:
            response = await client.post(f"{order_url}/process", json={"order_id": order_id})
            response.raise_for_status()
        except httpx.HTTPError as exc:
            _stats["failed"] += 1
            logger.warning(
                "checkout failed: %r", exc, extra={"context": {"order_id": order_id}}
            )


if __name__ == "__main__":
    asyncio.run(main())
