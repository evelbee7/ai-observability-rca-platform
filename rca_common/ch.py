"""Thin ClickHouse access helpers.

The driver is imported lazily so modules that only build queries or pure
logic can be imported (and unit-tested) without clickhouse-connect installed.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


def get_client(database: str | None = None):
    """Return a connected ClickHouse client.

    ``database=None`` connects without a default database (used by the
    migration runner before the schema exists).
    """
    import clickhouse_connect

    from rca_common.config import get_settings

    s = get_settings()
    kwargs: dict[str, Any] = dict(
        host=s.ch_host,
        port=s.ch_port,
        username=s.ch_user,
        password=s.ch_password,
        connect_timeout=10,
        send_receive_timeout=120,
    )
    if database is None:
        database = s.ch_db
    kwargs["database"] = database
    return clickhouse_connect.get_client(**kwargs)


def insert_rows(table: str, rows: list[dict]) -> int:
    """Insert a list of dict rows. Returns the number of rows written."""
    if not rows:
        return 0
    client = get_client()
    client.insert(table, rows)
    logger.debug("inserted %d rows into %s", len(rows), table)
    return len(rows)


def query_rows(query: str, parameters: dict | None = None) -> list[dict]:
    """Run a query and return rows as plain dicts."""
    client = get_client()
    result = client.query(query, parameters=parameters)
    return [dict(row) for row in result.named_results()]


def query_scalar(query: str, parameters: dict | None = None) -> Any:
    """Run a query and return the first column of the first row (or None)."""
    rows = query_rows(query, parameters)
    if not rows:
        return None
    first = rows[0]
    return next(iter(first.values()), None)
