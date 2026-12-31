"""Shared psycopg 3 async connection pool (plain SQL, no ORM).

Take a connection per request or per run task with `async with pool.connection()`.
Never store a connection on a long-lived object.
"""
from __future__ import annotations

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool


def create_pool(dsn: str, *, min_size: int = 2, max_size: int = 10) -> AsyncConnectionPool:
    """Build the pool without opening it. Call `await pool.open()` in the app lifespan."""
    return AsyncConnectionPool(
        conninfo=dsn,
        min_size=min_size,
        max_size=max_size,
        kwargs={"row_factory": dict_row},
        open=False,
    )


async def ping(pool: AsyncConnectionPool) -> bool:
    """Readiness probe: True when the database answers a trivial query."""
    try:
        async with pool.connection(timeout=2) as conn:
            await conn.execute("SELECT 1")
        return True
    except Exception:
        return False
