"""MCP registry: which servers a run may use, with credentials decrypted (doc 02, 2.5b; doc 03, 3.3).

Stored credentials: `auth_enc` is Fernet(JSON object of HTTP headers), `env_enc` is Fernet(JSON object of env vars).
Neither is ever returned by an API or logged.
"""
from __future__ import annotations

import json
import logging
from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from app.core import crypto
from app.mcp.client import ServerSpec

log = logging.getLogger("moa.mcp.registry")

RESOLVE_SQL = """
SELECT s.id, s.scope, s.name, s.display_name, s.transport, s.url, s.command, s.args, s.env_enc,
       s.auth_type, s.auth_enc, s.call_timeout_s, s.max_calls_per_run, s.requires_approval,
       x.allowed_tools
  FROM mcp_servers s
  LEFT JOIN persona_mcp_servers x ON x.mcp_server_id = s.id AND x.persona_id = %(pid)s
 WHERE s.is_enabled
   AND (s.scope IN ('builtin', 'global') OR s.owner_id = %(uid)s)
   AND NOT EXISTS (SELECT 1 FROM user_mcp_preferences p
                    WHERE p.mcp_server_id = s.id AND p.user_id = %(uid)s AND NOT p.is_enabled)
   AND (NOT EXISTS (SELECT 1 FROM persona_mcp_servers y WHERE y.persona_id = %(pid)s)
        OR x.persona_id IS NOT NULL)
 ORDER BY s.scope, s.name
"""


def mode_allows(row: dict[str, Any], tools: list[str], collection_ids: list[str], exclude: list[str]) -> bool:
    """Composer pills decide which servers are offered this turn. Pure, so it is unit-tested."""
    if row["name"] in exclude:
        return False
    if row["scope"] == "builtin":
        if row["name"] == "web_search":
            return "web_search" in tools or "deep_research" in tools
        if row["name"] == "rag":
            return bool(collection_ids) or "rag" in tools
        if row["name"] == "sandbox":
            return "code_sandbox" in tools
        return "mcp_tools" in tools
    return "mcp_tools" in tools


def to_spec(row: dict[str, Any], fernet_key: str) -> ServerSpec:
    def decrypt_json(blob: bytes | None) -> dict[str, str]:
        if not blob:
            return {}
        text = crypto.decrypt(fernet_key, blob)
        try:
            data = json.loads(text) if text else {}
        except ValueError:
            return {}
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}

    args = row["args"] if isinstance(row["args"], list) else []
    return ServerSpec(
        id=str(row["id"]), name=row["name"], display_name=row["display_name"], scope=row["scope"],
        transport=row["transport"], url=row["url"], command=row["command"], args=[str(a) for a in args],
        env=decrypt_json(row["env_enc"]), headers=decrypt_json(row["auth_enc"]) if row["auth_type"] != "tool_token" else {},
        auth_type=row["auth_type"], call_timeout_s=row["call_timeout_s"], max_calls_per_run=row["max_calls_per_run"],
        requires_approval=row["requires_approval"], allowed_tools=row["allowed_tools"],
    )


async def resolve_specs(
    conn: psycopg.AsyncConnection[Any], *, user_id: UUID | str, persona_id: UUID | str | None, fernet_key: str,
    tools: list[str], collection_ids: list[str], exclude: list[str], supports_tools: bool,
) -> list[ServerSpec]:
    """Servers this user may use in this run. Empty when the model cannot call tools."""
    if not supports_tools:
        return []
    cur = await conn.execute(RESOLVE_SQL, {"uid": user_id, "pid": persona_id})
    rows = await cur.fetchall()
    return [to_spec(r, fernet_key) for r in rows if mode_allows(r, tools, collection_ids, exclude)]


async def model_supports_tools(conn: psycopg.AsyncConnection[Any], upstream_name: str | None) -> bool:
    if not upstream_name:
        return False
    cur = await conn.execute("SELECT bool_or(supports_tools) AS ok FROM models WHERE upstream_name = %s", (upstream_name,))
    row = await cur.fetchone()
    return bool(row and row["ok"])


async def mark_status(conn: psycopg.AsyncConnection[Any], server_id: str, status: str, error: str | None) -> None:
    await conn.execute(
        "UPDATE mcp_servers SET status = %s, last_error = %s, last_checked_at = now() WHERE id = %s",
        (status, error, server_id),
    )


async def log_call(
    conn: psycopg.AsyncConnection[Any], *, user_id: str, message_id: str, server: ServerSpec, tool: str,
    status: str, duration_ms: int, args: Any,
) -> None:
    await conn.execute(
        """INSERT INTO mcp_call_log (user_id, message_id, mcp_server_id, server_name, tool_name, status,
                                     duration_ms, args_redacted)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
        (user_id, message_id, server.id, server.name, tool, status, duration_ms, Jsonb(args)),
    )
