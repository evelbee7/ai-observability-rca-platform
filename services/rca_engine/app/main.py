"""RCA engine HTTP API.

Endpoints:
- POST /analyze — run an RCA analysis (used by the anomaly detector, the
  benchmark runner and the CLI).
- POST /chat    — natural-language questions about incidents.
- GET  /healthz — liveness.

Handlers are synchronous on purpose: the LLM call is blocking and FastAPI
runs sync handlers in its threadpool, so event loops stay responsive.
"""

from __future__ import annotations

import logging
import os

from fastapi import FastAPI, HTTPException

from app import chat
from app.engine import NoSignalError, analyze
from rca_common import otelutil
from rca_common.schemas import AnalyzeRequest, ChatRequest, ChatResponse

logger = logging.getLogger("rca-engine")

app = FastAPI(title="rca-engine", version="0.1.0")

if os.environ.get("RCA_ENGINE_TELEMETRY", "0") == "1":
    otelutil.setup_telemetry("rca-engine")
    otelutil.instrument_app(app)


@app.get("/healthz")
async def healthz() -> dict:
    return {"status": "ok", "service": "rca-engine"}


@app.post("/analyze")
def analyze_endpoint(request: AnalyzeRequest) -> dict:
    try:
        incident = analyze(request)
    except NoSignalError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - LLM/backend failures -> 503
        logger.exception("analysis failed")
        raise HTTPException(status_code=503, detail=f"analysis failed: {exc!r}") from exc
    return {"incident_id": incident.id, "incident": incident.model_dump(mode="json")}


@app.post("/chat")
def chat_endpoint(request: ChatRequest) -> ChatResponse:
    return chat.answer(request.message)


def main() -> None:
    import uvicorn

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    uvicorn.run(app, host="0.0.0.0", port=8020, log_config=None)


if __name__ == "__main__":
    main()
