"""Stack health check — one command, clear verdicts.

Usage::

    python scripts/doctor.py

Checks every component the demo depends on and prints OK/FAIL with a hint
for each failure. Exit code 0 only when everything critical is healthy.
"""

from __future__ import annotations

import socket
import sys
from urllib.parse import urlparse

import httpx

from rca_common.config import get_settings


def _http_ok(url: str, timeout: float = 5.0) -> tuple[bool, str]:
    try:
        response = httpx.get(url, timeout=timeout)
        return response.status_code < 500, f"HTTP {response.status_code}"
    except httpx.HTTPError as exc:
        return False, repr(exc)[:80]


def _tcp_ok(host: str, port: int, timeout: float = 3.0) -> tuple[bool, str]:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True, "open"
    except OSError as exc:
        return False, str(exc)[:80]


def main() -> int:
    s = get_settings()
    checks: list[tuple[str, bool, str, str]] = []  # name, ok, detail, hint

    ok, detail = _http_ok(f"http://{s.ch_host}:{s.ch_port}/ping")
    checks.append(("ClickHouse", ok, detail, "docker compose up clickhouse; check CH_PORT"))

    broker_host, _, broker_port = s.kafka_brokers.partition(":")
    ok, detail = _tcp_ok(broker_host, int(broker_port or 9092))
    checks.append(("Redpanda/Kafka", ok, detail, "docker compose up redpanda"))

    ollama_base = s.llm_base_url.rstrip("/")
    if ollama_base.endswith("/v1"):
        ollama_base = ollama_base[: -len("/v1")]
    parsed = urlparse(ollama_base)
    ok, detail = _tcp_ok(parsed.hostname or "localhost", parsed.port or 11434)
    checks.append(("LLM endpoint", ok, detail, "is Ollama running / LLM_BASE_URL correct?"))
    if ok:
        tags_ok, tags_detail = _http_ok(f"{ollama_base}/api/tags")
        model_present = False
        if tags_ok:
            try:
                models = [
                    m.get("model", m.get("name", ""))
                    for m in httpx.get(f"{ollama_base}/api/tags", timeout=5.0).json().get("models", [])
                ]
                model_present = s.llm_model in models
            except Exception:  # noqa: BLE001
                pass
        checks.append((
            f"LLM model '{s.llm_model}'",
            model_present,
            ",".join(models)[:60] if tags_ok else tags_detail,
            "docker compose logs ollama-init  (first run downloads ~5 GB)",
        ))

    for name, url, hint in [
        ("OTel Collector", "http://localhost:4318/", "collector exposes 4318 (http)"),
        ("RCA engine", f"{s.rca_engine_url}/healthz", "docker compose logs rca-engine"),
        ("API", "http://localhost:8030/api/healthz", "docker compose logs api"),
        ("Chaos", f"{s.chaos_url}/healthz", "docker compose logs chaos"),
    ]:
        ok, detail = _http_ok(url)
        checks.append((name, ok, detail, hint))

    failed = False
    print(f"{'component':22s} {'status':7s} detail / hint")
    print("-" * 78)
    for name, ok, detail, hint in checks:
        mark = "OK" if ok else "FAIL"
        if not ok:
            failed = True
        print(f"{name:22s} {mark:7s} {detail}" + ("" if ok else f"  -> {hint}"))
    print("-" * 78)
    print("verdict:", "ALL GOOD" if not failed else "SOME CHECKS FAILED")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
