"""Generic demo microservice (order | payment | inventory | auth).

Run with::

    SERVICE_ROLE=payment python -m app.main

The service emits all three telemetry signals through OpenTelemetry
(traces, metrics, structured logs with trace context) and exposes an admin
endpoint for the chaos orchestrator to toggle failure modes at runtime.
"""

from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.config import downstream_urls, load_settings
from app.failure import DownstreamError, FailureState, SimulatedFailure
from rca_common import otelutil
from rca_common.schemas import FailureSpec

logger = logging.getLogger("generator")

settings = load_settings()
role = settings.service_role
downstream = downstream_urls(role)
failure_state = FailureState(role)
business: dict = {}

_http_client: httpx.AsyncClient | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _http_client
    _http_client = otelutil.instrument_http_client(
        httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=2.0))
    )
    logger.info(
        "service started",
        extra={"context": {"service": role, "downstream": list(downstream)}},
    )
    yield
    await _http_client.aclose()


app = FastAPI(title=f"demo-{role}", lifespan=lifespan)
otelutil.setup_telemetry(role, settings.otlp_endpoint)
otelutil.instrument_app(app)
business.update(otelutil.build_business_metrics(role))


@app.get("/healthz")
async def healthz() -> dict:
    return {"status": "ok", "service": role}


@app.post("/admin/failure")
async def admin_failure(spec: FailureSpec) -> dict:
    failure_state.update(spec)
    return {"service": role, "mode": spec.mode.value, "ok": True}


@app.post("/admin/reset")
async def admin_reset() -> dict:
    failure_state.reset()
    return {"service": role, "mode": "none", "ok": True}


@app.get("/admin/state")
async def admin_state() -> dict:
    return {
        "service": role,
        "mode": failure_state.spec.mode.value,
        "leaked_mb": round(failure_state.leaked_mb, 2),
    }


@app.exception_handler(SimulatedFailure)
async def simulated_failure_handler(request: Request, exc: SimulatedFailure):
    logger.error("request failed: %s", exc, extra={"context": {"service": role}}, exc_info=True)
    return JSONResponse(status_code=500, content={"error": str(exc), "service": role})


@app.exception_handler(DownstreamError)
async def downstream_error_handler(request: Request, exc: DownstreamError):
    logger.error("request failed: %s", exc, extra={"context": {"service": role}}, exc_info=True)
    return JSONResponse(status_code=502, content={"error": str(exc), "service": role})


async def call_downstream(name: str, base_url: str, order_id: str) -> dict:
    assert _http_client is not None, "lifecycle not started"
    started = time.perf_counter()
    try:
        response = await _http_client.post(f"{base_url}/process", json={"order_id": order_id})
        response.raise_for_status()
        return response.json()
    except httpx.HTTPError as exc:
        elapsed_ms = (time.perf_counter() - started) * 1000
        raise DownstreamError(
            f"{role}: downstream call to {name} failed after {elapsed_ms:.0f}ms: {exc!r}"
        ) from exc


@app.post("/process")
async def process(request: Request) -> dict:
    started = time.perf_counter()
    order_id = (await _json_body(request)).get("order_id") or uuid.uuid4().hex[:12]
    ok = True
    try:
        # Inject *before* fan-out so the failure is visible to upstream callers
        # exactly like a real degradation would be.
        await failure_state.apply()
        results = {}
        for name, base_url in downstream.items():
            results[name] = await call_downstream(name, base_url, order_id)
        failure_state.maybe_baseline_error(settings.baseline_error_rate)
        logger.info(
            "request processed",
            extra={"context": {"service": role, "order_id": order_id, "downstream": list(downstream)}},
        )
        return {"service": role, "ok": True, "order_id": order_id, "downstream": results}
    except (SimulatedFailure, DownstreamError):
        ok = False
        raise
    finally:
        business["observe_request"]((time.perf_counter() - started) * 1000, ok)


async def _json_body(request: Request) -> dict:
    try:
        body = await request.json()
        return body if isinstance(body, dict) else {}
    except Exception:  # noqa: BLE001 - empty/non-JSON bodies are fine
        return {}


def main() -> None:
    import uvicorn

    otelutil.configure_logging(f"demo-{role}", settings.log_level)
    uvicorn.run(app, host="0.0.0.0", port=settings.port, log_config=None)


if __name__ == "__main__":
    main()
