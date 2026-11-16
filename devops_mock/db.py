"""Database access for the mock ADO service (psycopg 3 connection pool, dict rows)."""
from __future__ import annotations

from pathlib import Path

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

SCHEMA_SQL = Path(__file__).with_name("schema.sql")
_pools: dict[str, ConnectionPool] = {}


def get_pool(dsn: str) -> ConnectionPool:
    if dsn not in _pools:
        _pools[dsn] = ConnectionPool(dsn, min_size=1, max_size=4, kwargs={"row_factory": dict_row},
                                     open=True)
    return _pools[dsn]


def close_pools() -> None:
    for pool in _pools.values():
        pool.close()
    _pools.clear()


def apply_schema(dsn: str) -> None:
    with get_pool(dsn).connection() as conn:
        conn.execute(SCHEMA_SQL.read_text())
