"""Static topology of the demo application.

Used by the RCA context builder (neighbor stats), the chat parser (service
name extraction) and as a fallback Service Map when no spans have been
collected yet.
"""

from __future__ import annotations

import re

SERVICE_DEPS: dict[str, list[str]] = {
    # service -> services it calls (downstream)
    "order": ["payment", "inventory", "auth"],
    "payment": ["auth"],
    "inventory": [],
    "auth": [],
}

KNOWN_SERVICES: list[str] = list(SERVICE_DEPS)

_UPSTREAM: dict[str, list[str]] = {name: [] for name in KNOWN_SERVICES}
for _source, _targets in SERVICE_DEPS.items():
    for _target in _targets:
        _UPSTREAM[_target].append(_source)


def downstream(service: str) -> list[str]:
    """Services that ``service`` calls."""
    return list(SERVICE_DEPS.get(service, []))


def upstream(service: str) -> list[str]:
    """Services that call ``service``."""
    return list(_UPSTREAM.get(service, []))


def neighborhood(service: str) -> list[str]:
    """The service plus its direct upstream and downstream neighbours."""
    seen: dict[str, None] = {}
    for name in [service, *upstream(service), *downstream(service)]:
        seen.setdefault(name, None)
    return list(seen)


def find_services_in_text(text: str) -> list[str]:
    """Detect known service names in free-form user text (chat queries)."""
    found: list[str] = []
    for name in KNOWN_SERVICES:
        if re.search(rf"\b{re.escape(name)}\b", text, flags=re.IGNORECASE):
            found.append(name)
    return found
