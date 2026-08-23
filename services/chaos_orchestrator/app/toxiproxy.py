"""toxiproxy control: network fault injection between services.

Static proxies are declared once and created at orchestrator startup; the
demo services call each other *through* them (see docker-compose), so adding
latency or a timeout is a toxiproxy API call — no service restarts, no code
changes in the generators.
"""

from __future__ import annotations

import logging

import httpx

from rca_common.config import get_settings

logger = logging.getLogger("chaos.toxiproxy")

TOXIC_NAME = "chaos_latency"

# proxy name -> (listen, upstream)
PROXIES: dict[str, tuple[str, str]] = {
    "order_to_payment": ("0.0.0.0:8021", "payment:8002"),
    "order_to_inventory": ("0.0.0.0:8022", "inventory:8003"),
    "order_to_auth": ("0.0.0.0:8023", "auth:8004"),
    "payment_to_auth": ("0.0.0.0:8024", "auth:8004"),
}


def _base() -> str:
    return get_settings().toxiproxy_url.rstrip("/")


def ensure_proxies(client: httpx.AsyncClient) -> None:
    """Create all static proxies (idempotent — 409 means already present)."""
    for name, (listen, upstream) in PROXIES.items():
        try:
            response = client.post(
                f"{_base()}/proxies",
                json={"name": name, "listen": listen, "upstream": upstream},
            )
            if response.status_code in (200, 201):
                logger.info("created toxiproxy %s (%s -> %s)", name, listen, upstream)
            elif response.status_code == 409:
                logger.debug("toxiproxy %s already exists", name)
            else:
                logger.warning(
                    "toxiproxy create %s -> %s %s", name, response.status_code, response.text
                )
        except httpx.HTTPError as exc:
            logger.warning("toxiproxy unreachable for %s: %r", name, exc)


def set_latency(client: httpx.AsyncClient, proxy: str, latency_ms: int) -> None:
    response = client.post(
        f"{_base()}/proxies/{proxy}/toxics",
        json={
            "name": TOXIC_NAME,
            "type": "latency",
            "stream": "downstream",
            "toxicity": 1.0,
            "attributes": {"latency": latency_ms},
        },
    )
    response.raise_for_status()
    logger.info("injected %sms latency on proxy %s", latency_ms, proxy)


def clear_toxics(client: httpx.AsyncClient, proxy: str) -> None:
    """Remove our latency toxic; missing toxic is not an error."""
    response = client.delete(f"{_base()}/proxies/{proxy}/toxics/{TOXIC_NAME}")
    if response.status_code not in (200, 204, 404):
        response.raise_for_status()
    logger.info("cleared toxics on proxy %s", proxy)
