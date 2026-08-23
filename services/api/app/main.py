"""Frontend-facing API service.

Routes are mounted under ``/api`` (kept verbatim by both the vite dev proxy
and the nginx production proxy). Chaos and chat are proxied to their owning
services so the frontend has exactly one origin to talk to.
"""

from __future__ import annotations

import logging
import os

import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app import queries
from rca_common.config import get_settings

logger = logging.getLogger("api")

app = FastAPI(title="rca-platform-api", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("CORS_ORIGINS", "http://localhost:5173,http://localhost:8080").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)

_settings = get_settings()


class ChatBody(BaseModel):
    message: str


@app.get("/api/healthz")
async def healthz() -> dict:
    return {"status": "ok", "service": "api"}


# --- incidents ----------------------------------------------------------------


@app.get("/api/incidents")
async def incidents(service: str | None = None, limit: int = Query(50, le=200)) -> list[dict]:
    return [i.model_dump(mode="json") for i in queries.list_incidents(service, limit)]


@app.get("/api/incidents/{incident_id}")
async def incident_detail(incident_id: str) -> dict:
    incident = queries.get_incident(incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="incident not found")
    return incident.model_dump(mode="json")


@app.get("/api/anomalies")
async def anomalies(limit: int = Query(100, le=500)) -> list[dict]:
    return queries.anomalies_list(limit)


# --- services & telemetry -------------------------------------------------------


@app.get("/api/services")
async def services() -> list[dict]:
    return queries.services_summary()


@app.get("/api/services/{service}/timeseries")
async def service_timeseries(
    service: str, metric: str = "latency", minutes: int = Query(60, le=360)
) -> dict:
    try:
        return queries.timeseries(service, metric, minutes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/service-map")
async def service_map() -> dict:
    return queries.service_map()


# --- chat (proxied to the RCA engine) ---------------------------------------------


@app.post("/api/chat")
async def chat(body: ChatBody) -> dict:
    async with httpx.AsyncClient(timeout=httpx.Timeout(300.0)) as client:
        try:
            response = await client.post(
                f"{_settings.rca_engine_url}/chat", json={"message": body.message}
            )
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=503, detail=f"rca-engine unreachable: {exc!r}") from exc
    if response.status_code != 200:
        raise HTTPException(status_code=response.status_code, detail=response.text[:500])
    return response.json()


# --- chaos (proxied to the orchestrator) --------------------------------------------


async def _chaos_request(method: str, path: str, json_body: dict | None = None) -> dict:
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as client:
        try:
            response = await client.request(method, f"{_settings.chaos_url}{path}", json=json_body)
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=503, detail=f"chaos unreachable: {exc!r}") from exc
    if response.status_code >= 400:
        raise HTTPException(status_code=response.status_code, detail=response.text[:500])
    return response.json()


@app.get("/api/scenarios")
async def scenarios() -> list[dict]:
    return await _chaos_request("GET", "/scenarios")


@app.get("/api/scenarios/active")
async def scenarios_active() -> dict:
    return await _chaos_request("GET", "/active")


@app.post("/api/scenarios/{name}/start")
async def scenario_start(name: str, body: dict | None = None) -> dict:
    return await _chaos_request("POST", f"/scenarios/{name}/start", body or {})


@app.post("/api/scenarios/{name}/stop")
async def scenario_stop(name: str) -> dict:
    return await _chaos_request("POST", f"/scenarios/{name}/stop")


@app.post("/api/chaos/stop")
async def chaos_stop() -> dict:
    return await _chaos_request("POST", "/stop")


def main() -> None:
    import uvicorn

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    uvicorn.run(app, host="0.0.0.0", port=8030, log_config=None)


if __name__ == "__main__":
    main()
