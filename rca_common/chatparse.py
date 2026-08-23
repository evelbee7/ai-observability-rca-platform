"""Natural-language query parsing for the chat interface.

Extracts known service names, a wall-clock time reference ("at 14:32") and
"last N minutes" windows from free-form text. Kept in ``rca_common`` (pure
logic, no IO) so it is trivially unit-testable.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

from rca_common.graph import find_services_in_text

_TIME_RE = re.compile(r"\b(?:at\s+)?(\d{1,2}):(\d{2})\b")
_LAST_N_RE = re.compile(r"\blast\s+(\d{1,3})\s*min", re.IGNORECASE)


def parse_query(message: str) -> dict:
    """Extract services and an optional time reference from user text."""
    services = find_services_in_text(message)
    when: datetime | None = None
    minutes_window: int | None = None

    match = _TIME_RE.search(message)
    if match:
        hour, minute = int(match.group(1)), int(match.group(2))
        if 0 <= hour < 24 and 0 <= minute < 60:
            now = datetime.now(UTC)
            when = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if when > now:  # a time "in the future" means yesterday
                when -= timedelta(days=1)

    match = _LAST_N_RE.search(message)
    if match:
        minutes_window = min(int(match.group(1)), 120)
    return {"services": services, "when": when, "minutes_window": minutes_window}
