"""Per-role configuration for the demo microservices.

One codebase, four roles (order | payment | inventory | auth) selected with
``SERVICE_ROLE``. Downstream URLs default to direct connections for local
runs; docker-compose points them through toxiproxy so the chaos orchestrator
can inject network latency without touching service code.
"""

from __future__ import annotations

import os

from pydantic_settings import BaseSettings


class GeneratorSettings(BaseSettings):
    service_role: str = "order"
    port: int = 8001

    # Downstream base URLs. In the compose stack `order` and `payment` call
    # through toxiproxy ports (8021..8024) — see services/chaos_orchestrator.
    payment_base_url: str = "http://localhost:8002"
    inventory_base_url: str = "http://localhost:8003"
    auth_base_url: str = "http://localhost:8004"

    # Baseline "healthy noise": rare organic errors so the system never sees
    # a sterile environment (and thresholds must be calibrated, not trivial).
    baseline_error_rate: float = 0.005

    otlp_endpoint: str = "http://otel-collector:4317"

    log_level: str = "INFO"


def downstream_urls(role: str) -> dict[str, str]:
    """Map a role to the URLs of the services it calls."""
    deps: dict[str, list[str]] = {
        "order": ["payment", "inventory", "auth"],
        "payment": ["auth"],
        "inventory": [],
        "auth": [],
    }
    s = GeneratorSettings()
    urls = {
        "payment": s.payment_base_url,
        "inventory": s.inventory_base_url,
        "auth": s.auth_base_url,
    }
    return {name: urls[name] for name in deps.get(role, [])}


def port_for_role(role: str) -> int:
    return {"order": 8001, "payment": 8002, "inventory": 8003, "auth": 8004}.get(role, 8001)


def load_settings() -> GeneratorSettings:
    s = GeneratorSettings()
    if os.environ.get("PORT"):
        s.port = int(os.environ["PORT"])
    elif not os.environ.get("SERVICE_ROLE"):
        s.port = 8001
    else:
        s.port = port_for_role(s.service_role)
    return s
