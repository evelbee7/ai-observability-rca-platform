"""Log template mining facade.

Drain3 clusters similar log lines into parameterized templates
(``"user 42 paid 99 usd"`` -> ``"user <NUM> paid <NUM> usd"``). This is the
context-compression core: the RCA prompt ships *templates + counts* instead
of thousands of near-identical lines.

Messages are pre-masked with deterministic regexes before clustering so the
result is stable regardless of whether Drain3 is installed. If the optional
``drain3`` package is missing, the masker alone acts as a decent fallback
miner — the platform degrades but keeps working.
"""

from __future__ import annotations

import hashlib
import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)

# Order matters: quoted strings first (hides everything inside them), then
# structural identifiers (UUID/IP), then bare numbers. Hex tokens are masked
# only when they contain at least one digit (double lookahead), so plain
# English words that happen to consist of hex characters ("feed", "added")
# survive.
_MASK_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r'"[^"]*"'), "<STR>"),
    (re.compile(r"'[^']*'"), "<STR>"),
    (
        re.compile(
            r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
            r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
        ),
        "<UUID>",
    ),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b"), "<IP>"),
    (
        re.compile(
            r"\b(?=[0-9a-fA-F]{4,}\b)(?=[0-9a-fA-F]*[a-fA-F])(?=[0-9a-fA-F]*\d)"
            r"[0-9a-fA-F]+\b"
        ),
        "<HEX>",
    ),
    (re.compile(r"\b\d+(?:\.\d+)?\b"), "<NUM>"),
    (re.compile(r"\s+"), " "),
]


def mask_message(message: str) -> str:
    """Replace variable parts of a log line with stable placeholders."""
    result = message
    for pattern, replacement in _MASK_PATTERNS:
        result = pattern.sub(replacement, result)
    return result.strip()


def template_id_for(template: str) -> str:
    """Stable short id derived from the template text itself."""
    return hashlib.sha1(template.encode("utf-8")).hexdigest()[:16]


class TemplateMinerFacade:
    """Drain3 wrapper with a dependency-free fallback miner."""

    def __init__(self, persist_path: str | None = None) -> None:
        self._persist_path = persist_path
        self._miner = None
        if persist_path:
            Path(persist_path).parent.mkdir(parents=True, exist_ok=True)
        try:
            from drain3 import TemplateMiner
            from drain3.file_persistence import FilePersistence

            if persist_path:
                self._miner = TemplateMiner(persistence=FilePersistence(persist_path))
            else:
                self._miner = TemplateMiner()
        except Exception as exc:  # noqa: BLE001 - optional dependency
            logger.warning("drain3 unavailable (%s); using fallback mask miner", exc)

    @property
    def uses_drain3(self) -> bool:
        return self._miner is not None

    def add(self, message: str) -> tuple[str, str]:
        """Cluster one message; returns ``(template_id, template)``."""
        masked = mask_message(message)
        if self._miner is not None:
            try:
                result = self._miner.add(masked)
                # drain3 >=0.9.11 returns TemplateMinerResult; older versions
                # return a (template, template_id) tuple. Handle both.
                template = getattr(result, "template", None)
                template_id = getattr(result, "template_id", None)
                if template is None and isinstance(result, tuple):
                    template, template_id = result[0], result[1]
                if template:
                    return str(template_id or template_id_for(template)), str(template)
            except Exception as exc:  # noqa: BLE001 - degrade, never crash ingestion
                logger.warning("drain3 add() failed (%s); falling back to mask", exc)
        template = mask_message(message)
        return template_id_for(template), template
