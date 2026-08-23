"""Chaos orchestrator HTTP API.

Starts/stops fault-injection scenarios over clean primitives:

- ``errors`` / ``slow`` / ``leak`` / ``cpu`` -> generator admin endpoints
- ``netlat``                             -> toxiproxy toxic on a proxy
- ``bad_deploy``                         -> errors mode + a deploy_events row
  (the change record is what lets the RCA engine correctly blame a release)

Scenarios are YAML files shared with the benchmark runner; this service is
the single enforcement point, so the UI "Inject failure" button and the
benchmark drive exactly the same faults.
"""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

import httpx
import yaml
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from app import toxiproxy
from rca_common import ch
from rca_common.schemas import FailureMode, FailureSpec, ScenarioDef, load_scenario

logger = logging.getLogger("chaos")

GENERATOR_PORTS = {"order": 8001, "payment": 8002, "inventory": 8003, "auth": 8004}


class StartRequest(BaseModel):
    duration_min: int | None = None  # overrides the scenario default


def service_url(name: str) -> str:
    template = os.environ.get("SERVICE_URL_TEMPLATE", "http://{service}:{port}")
    return template.format(service=name, port=GENERATOR_PORTS.get(name, 8000))


def load_scenarios() -> dict[str, ScenarioDef]:
    scenario_dir = Path(os.environ.get("SCENARIO_DIR", "benchmark/scenarios"))
    scenarios: dict[str, ScenarioDef] = {}
    for file in sorted(scenario_dir.glob("*.yaml")):
        data = yaml.safe_load(file.read_text(encoding="utf-8"))
        scenario = load_scenario(data)
        scenarios[scenario.name] = scenario
        logger.info("loaded scenario %s (%s)", scenario.name, scenario.injection.type)
    return scenarios


SCENARIOS: dict[str, ScenarioDef] = {}
_active: dict[str, dict] = {}
_http: httpx.AsyncClient | None = None
_bg_tasks: set[asyncio.Task] = set()


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _http
    _http = httpx.AsyncClient(timeout=httpx.Timeout(10.0))
    SCENARIOS.update(load_scenarios())
    # toxiproxy may still be booting; retry proxy creation in the background.
    task = asyncio.create_task(_ensure_proxies_with_retry())
    _bg_tasks.add(task)
    yield
    for pending in _bg_tasks:
        pending.cancel()
    await _http.aclose()


app = FastAPI(title="chaos-orchestrator", lifespan=lifespan)


async def _ensure_proxies_with_retry() -> None:
    assert _http is not None
    for _ in range(30):
        try:
            toxiproxy.ensure_proxies(_http)
            return
        except Exception:  # noqa: BLE001 - retry until toxiproxy is up
            await asyncio.sleep(2)
    logger.error("could not reach toxiproxy; netlat scenarios will fail")


@app.get("/healthz")
async def healthz() -> dict:
    return {"status": "ok", "scenarios": len(SCENARIOS), "active": list(_active)}


@app.get("/scenarios")
async def list_scenarios() -> list[dict]:
    return [s.model_dump() for s in SCENARIOS.values()]


@app.get("/active")
async def active_scenarios() -> dict:
    return {name: info for name, info in _active.items()}


@app.post("/scenarios/{name}/start")
async def start_scenario(name: str, request: StartRequest | None = None) -> dict:
    scenario = SCENARIOS.get(name)
    if scenario is None:
        raise HTTPException(status_code=404, detail=f"unknown scenario: {name}")
    if name in _active:
        return {"status": "already_running", "scenario": name}

    duration_min = (request.duration_min if request and request.duration_min else None) \
        or scenario.injection.duration_min
    await _apply_injection(scenario, duration_min)
    _active[name] = {
        "started_at": datetime.now(UTC).isoformat(),
        "duration_min": duration_min,
    }
    task = asyncio.create_task(_auto_stop(name, duration_min))
    _bg_tasks.add(task)
    logger.warning("scenario %s STARTED (%s on %s, %s min)", name,
                   scenario.injection.type, scenario.injection.target, duration_min)
    return {"status": "started", "scenario": name, "duration_min": duration_min}


@app.post("/scenarios/{name}/stop")
async def stop_scenario(name: str) -> dict:
    if name not in _active:
        raise HTTPException(status_code=404, detail=f"scenario not running: {name}")
    await _stop(name)
    return {"status": "stopped", "scenario": name}


@app.post("/stop")
async def stop_all() -> dict:
    for name in list(_active):
        await _stop(name)
    return {"status": "stopped_all"}


async def _apply_injection(scenario: ScenarioDef, duration_min: int) -> None:
    assert _http is not None
    injection = scenario.injection
    target = injection.target

    if injection.type == "netlat":
        proxy = injection.proxy or f"order_to_{target}"
        try:
            toxiproxy.set_latency(_http, proxy, injection.latency_ms)
        except (httpx.HTTPError, KeyError) as exc:
            raise HTTPException(status_code=502, detail=f"toxiproxy failed: {exc!r}") from exc
        return

    if injection.type == "bad_deploy":
        _record_deploy_event(
            target,
            version=f"chaos-{scenario.name[:24]}",
            description=f"chaos scenario {scenario.name}: buggy release",
        )
        spec = FailureSpec(mode=FailureMode.ERRORS, rate=injection.rate)
    elif injection.type == "errors":
        spec = FailureSpec(mode=FailureMode.ERRORS, rate=injection.rate)
    elif injection.type == "slow":
        spec = FailureSpec(mode=FailureMode.SLOW, latency_ms=injection.latency_ms)
    elif injection.type == "leak":
        spec = FailureSpec(mode=FailureMode.LEAK, leak_mb=injection.leak_mb)
    elif injection.type == "cpu":
        spec = FailureSpec(mode=FailureMode.CPU, cpu_ms=injection.cpu_ms)
    else:  # pragma: no cover - validated by pydantic
        raise HTTPException(status_code=400, detail="unknown injection type")

    url = service_url(target)
    try:
        response = await _http.post(f"{url}/admin/failure", json=spec.model_dump())
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502, detail=f"generator {target} unreachable ({url}): {exc!r}"
        ) from exc


async def _stop(name: str) -> None:
    assert _http is not None
    scenario = SCENARIOS[name]
    info = _active.pop(name, None)
    injection = scenario.injection

    if injection.type == "netlat":
        proxy = injection.proxy or f"order_to_{target_of(scenario)}"
        try:
            toxiproxy.clear_toxics(_http, proxy)
        except httpx.HTTPError as exc:
            logger.warning("failed clearing toxic on %s: %r", proxy, exc)
    else:
        url = service_url(injection.target)
        try:
            response = await _http.post(f"{url}/admin/reset")
            response.raise_for_status()
        except httpx.HTTPError as exc:
            logger.warning("failed resetting %s: %r", injection.target, exc)
    logger.warning(
        "scenario %s STOPPED (was started at %s)", name, (info or {}).get("started_at")
    )


def target_of(scenario: ScenarioDef) -> str:
    return scenario.injection.target


async def _auto_stop(name: str, duration_min: int) -> None:
    try:
        await asyncio.sleep(duration_min * 60)
        if name in _active:
            await _stop(name)
    except asyncio.CancelledError:
        pass


def _record_deploy_event(service: str, version: str, description: str) -> None:
    try:
        ch.insert_rows(
            "deploy_events",
            [
                {
                    "timestamp": datetime.now(UTC),
                    "service": service,
                    "version": version,
                    "kind": "deploy",
                    "description": description,
                }
            ],
        )
    except Exception:  # noqa: BLE001 - chaos must not depend on storage health
        logger.exception("failed recording deploy event (RCA loses the change signal)")


def main() -> None:
    import uvicorn

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    uvicorn.run(app, host="0.0.0.0", port=8010, log_config=None)


if __name__ == "__main__":
    main()
