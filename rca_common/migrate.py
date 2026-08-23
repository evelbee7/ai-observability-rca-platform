"""Idempotent SQL migration runner.

Usage (host or container)::

    python -m rca_common.migrate [--dir db/migrations]

Every migration must be written with IF NOT EXISTS semantics; the runner
executes files in lexical order and splits them on ``;``. Comments starting
with ``--`` are preserved — ClickHouse accepts leading comments per statement.
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

logger = logging.getLogger(__name__)


def run_migrations(migrations_dir: str | Path) -> list[str]:
    """Apply all pending migrations. Returns the list of executed files."""
    from rca_common.ch import get_client

    path = Path(migrations_dir)
    if not path.is_dir():
        raise FileNotFoundError(f"migrations directory not found: {path.resolve()}")

    client = get_client(database=None)  # connect without requiring the schema db
    applied: list[str] = []
    for file in sorted(path.glob("*.sql")):
        statements = [s.strip() for s in file.read_text(encoding="utf-8").split(";")]
        executed_any = False
        for statement in statements:
            if not statement or all(
                line.strip().startswith("--") or not line.strip()
                for line in statement.splitlines()
            ):
                continue
            client.command(statement)
            executed_any = True
        if executed_any:
            applied.append(file.name)
            logger.info("applied migration %s", file.name)
    return applied


def main() -> None:
    parser = argparse.ArgumentParser(description="Apply ClickHouse migrations")
    parser.add_argument(
        "--dir",
        default=None,
        help="Path to the migrations directory (default: from settings)",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO)
    from rca_common.config import get_settings

    migrations_dir = args.dir or get_settings().migrations_dir
    applied = run_migrations(migrations_dir)
    print(f"Applied {len(applied)} migration file(s): {', '.join(applied) or '-'}")


if __name__ == "__main__":
    main()
