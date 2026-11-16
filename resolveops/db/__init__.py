"""ResolveOps database helpers (psycopg 3 pool with dict rows)."""
from __future__ import annotations

from pathlib import Path

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from resolveops.config import get_settings

SCHEMA_SQL = Path(__file__).with_name("schema.sql")
_pools: dict[str, ConnectionPool] = {}


def get_pool(dsn: str | None = None) -> ConnectionPool:
    dsn = dsn or get_settings().db.database_url
    if dsn not in _pools:
        _pools[dsn] = ConnectionPool(dsn, min_size=1, max_size=5, kwargs={"row_factory": dict_row}, open=True)
    return _pools[dsn]


def apply_schema(dsn: str | None = None) -> None:
    with get_pool(dsn).connection() as conn:
        conn.execute(SCHEMA_SQL.read_text())


def close_pools() -> None:
    for p in _pools.values():
        p.close()
    _pools.clear()
