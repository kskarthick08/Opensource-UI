"""Model registry reads with per-user visibility (doc 02, 2.6; doc 05, 5.3). One rule, used everywhere."""
from __future__ import annotations

from typing import Any

import psycopg

# %(uid)s = user id, %(admin)s = whether the caller is an admin. Disabled models and disabled endpoints never match.
VISIBLE = """
    m.is_enabled AND e.is_enabled AND (
        m.visibility = 'all'
        OR %(admin)s
        OR (m.visibility = 'restricted'
            AND EXISTS (SELECT 1 FROM model_permissions p WHERE p.model_id = m.id AND p.user_id = %(uid)s))
    )
"""
PUBLIC_COLS = ("m.alias, m.display_name, m.supports_vision, m.supports_reasoning, m.supports_tools, "
               "m.context_window")


async def list_visible(conn: psycopg.AsyncConnection[Any], user: dict[str, Any]) -> list[dict[str, Any]]:
    cur = await conn.execute(
        f"""SELECT {PUBLIC_COLS} FROM models m JOIN llm_endpoints e ON e.id = m.endpoint_id
             WHERE {VISIBLE} ORDER BY m.sort_order, m.display_name""",
        {"uid": user["id"], "admin": user["role"] == "admin"},
    )
    return await cur.fetchall()


async def resolve(
    conn: psycopg.AsyncConnection[Any], user: dict[str, Any], alias: str | None
) -> dict[str, Any] | None:
    """The visible model row for an alias, or the first visible model when alias is None. Never trusts the client."""
    params = {"uid": user["id"], "admin": user["role"] == "admin", "alias": alias}
    cur = await conn.execute(
        f"""SELECT m.alias, m.upstream_name, m.reasoning_format, m.supports_vision, m.supports_tools,
                   m.supports_reasoning FROM models m
              JOIN llm_endpoints e ON e.id = m.endpoint_id
             WHERE {VISIBLE} AND (%(alias)s::text IS NULL OR m.alias = %(alias)s)
             ORDER BY m.sort_order LIMIT 1""",
        params,
    )
    return await cur.fetchone()
