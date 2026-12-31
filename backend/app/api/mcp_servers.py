"""MCP server registry endpoints (doc 05, 5.7b) and the persona allow-list link (5.7)."""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import psycopg
from fastapi import APIRouter, Depends, Response
from langchain_core.messages import ToolMessage
from psycopg.sql import SQL, Identifier
from psycopg.types.json import Jsonb

from app.api.admin import audit
from app.api.schemas import McpPreferenceIn, McpServerIn, McpServerPatch, McpTestIn, PersonaMcpIn
from app.core import crypto
from app.core.deps import Deps, current_user, get_deps
from app.core.errors import ApiError
from app.mcp.client import ServerSpec, build_mcp_toolset
from app.mcp.envelope import raw_text
from app.mcp.registry import to_spec
from app.mcp.tokens import sign_tool_token
from app.mcp.urlguard import validate_mcp_url

router = APIRouter(prefix="/mcp-servers")
persona_router = APIRouter(prefix="/personas")

RESERVED_NAMES = {"web_search", "rag", "sandbox", "unknown"}  # connections are keyed by name
PUBLIC = ("id", "scope", "name", "display_name", "description", "transport", "url", "status", "last_checked_at",
          "last_error", "is_enabled", "requires_approval", "call_timeout_s", "max_calls_per_run")
SELECT = ("SELECT s.*, COALESCE(p.is_enabled, true) AS pref FROM mcp_servers s "
          "LEFT JOIN user_mcp_preferences p ON p.mcp_server_id = s.id AND p.user_id = %(uid)s ")
VISIBLE = "(s.scope IN ('builtin', 'global') OR s.owner_id = %(uid)s)"


def present(row: dict[str, Any]) -> dict[str, Any]:
    out = {k: row[k] for k in PUBLIC}
    out.update(has_auth=row["auth_enc"] is not None, tools=row["tools_cache"], preference={"is_enabled": row["pref"]})
    return out


def can_edit(row: dict[str, Any], user: dict[str, Any]) -> bool:
    if row["scope"] in ("builtin", "global"):
        return user["role"] == "admin"
    return str(row["owner_id"]) == str(user["id"])


async def get_visible(conn: Any, user: dict[str, Any], server_id: str) -> dict[str, Any]:
    cur = await conn.execute(f"{SELECT} WHERE s.id = %(id)s AND {VISIBLE}", {"uid": user["id"], "id": server_id})
    row = await cur.fetchone()
    if row is None:
        raise ApiError(404, "not_found", "MCP server not found")
    return row


async def allowed_hosts(conn: Any) -> list[str]:
    cur = await conn.execute("SELECT value FROM app_settings WHERE key = 'mcp_allowed_hosts'")
    row = await cur.fetchone()
    return [str(h) for h in row["value"]] if row and isinstance(row["value"], list) else []


def auth_headers(auth: Any) -> dict[str, str]:
    if auth is None or auth.type == "none":
        return {}
    if auth.type == "bearer":
        return {"Authorization": f"Bearer {auth.token}"} if auth.token else {}
    return dict(auth.headers)


def seal(deps: Deps, data: dict[str, str]) -> bytes | None:
    return crypto.encrypt(deps.fernet_key, json.dumps(data)) if data else None


async def handshake(deps: Deps, spec: ServerSpec, user: dict[str, Any]) -> list[dict[str, str]]:
    """Connect once and list tools. Raises 422 mcp_unreachable / mcp_auth_failed and saves nothing."""
    token = sign_tool_token(deps.tool_token_secret, sub=str(user["id"]), run="handshake")
    ts = await build_mcp_toolset([spec], token)
    if spec.name in ts.unreachable:
        reason = ts.unreachable[spec.name]
        code = "mcp_auth_failed" if any(s in reason for s in ("401", "403", "Unauthorized", "Forbidden")) else "mcp_unreachable"
        raise ApiError(422, code, f"Could not connect: {reason[:200]}")
    return [{"name": t.metadata["mcp_tool"], "description": (t.description or "")[:1000]} for t in ts.tools]


@router.get("")
async def list_servers(user: dict = Depends(current_user), deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        cur = await conn.execute(f"{SELECT} WHERE {VISIBLE} ORDER BY s.scope, s.name", {"uid": user["id"]})
        return {"items": [present(r) for r in await cur.fetchall()]}


@router.post("", status_code=201)
async def create_server(body: McpServerIn, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    admin = user["role"] == "admin"
    if (body.scope == "global" or body.transport == "stdio") and not admin:
        raise ApiError(403, "forbidden", "Only admins can create global or stdio servers")
    if body.transport == "stdio":
        if not body.command:
            raise ApiError(422, "validation_error", "stdio servers require a command")
        body.scope = "global"
    elif not body.url:
        raise ApiError(422, "validation_error", "http servers require a url")
    if body.name in RESERVED_NAMES:
        raise ApiError(409, "conflict", "That name is reserved for a built-in server")
    async with deps.pool.connection() as conn:
        if body.url:
            await validate_mcp_url(body.url, await allowed_hosts(conn))
        headers = auth_headers(body.auth)
        spec = ServerSpec(id="new", name=body.name, display_name=body.display_name, scope=body.scope,
                          transport=body.transport, url=body.url, command=body.command, args=body.args,
                          env=body.env, headers=headers, call_timeout_s=body.call_timeout_s)
        tools = await handshake(deps, spec, user)
        owner = user["id"] if body.scope == "user" else None
        try:
            async with conn.transaction():
                cur = await conn.execute(
                    """INSERT INTO mcp_servers (scope, owner_id, name, display_name, description, transport, url, command,
                           args, env_enc, auth_type, auth_enc, call_timeout_s, max_calls_per_run, requires_approval,
                           status, last_checked_at, tools_cache, tools_cache_at)
                       VALUES (%s::mcp_scope, %s, %s, %s, %s, %s::mcp_transport, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                               'healthy', now(), %s, now())
                       RETURNING id""",
                    (body.scope, owner, body.name, body.display_name, body.description, body.transport, body.url,
                     body.command, Jsonb(body.args), seal(deps, body.env), body.auth.type, seal(deps, headers),
                     body.call_timeout_s, body.max_calls_per_run, body.requires_approval, Jsonb(tools)),
                )
                new_id = (await cur.fetchone())["id"]
                await audit(conn, user, "mcp.create", str(new_id), {"name": body.name, "scope": body.scope})
        except psycopg.errors.UniqueViolation as exc:
            raise ApiError(409, "conflict", "A server with that name already exists") from exc
        row = await get_visible(conn, user, str(new_id))
    return present(row)


@router.get("/{server_id}")
async def get_server(server_id: str, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        return present(await get_visible(conn, user, server_id))


@router.delete("/{server_id}", status_code=204)
async def delete_server(server_id: str, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)) -> Response:
    async with deps.pool.connection() as conn:
        row = await get_visible(conn, user, server_id)
        if row["scope"] == "builtin":
            raise ApiError(403, "forbidden", "Built-in servers cannot be deleted")
        if not can_edit(row, user):
            raise ApiError(403, "forbidden", "You cannot delete this server")
        async with conn.transaction():
            await conn.execute("DELETE FROM mcp_servers WHERE id = %s", (server_id,))
            await audit(conn, user, "mcp.delete", server_id, {"name": row["name"]})
    return Response(status_code=204)


@router.patch("/{server_id}")
async def patch_server(
    server_id: str, body: McpServerPatch, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    changes = body.model_dump(exclude_unset=True)
    async with deps.pool.connection() as conn:
        row = await get_visible(conn, user, server_id)
        if not can_edit(row, user):
            raise ApiError(403, "forbidden", "You cannot edit this server")
        if row["scope"] == "builtin" and set(changes) - {"is_enabled"}:
            raise ApiError(403, "forbidden", "Built-in servers only allow enabling or disabling")
        if changes.get("url"):
            await validate_mcp_url(changes["url"], await allowed_hosts(conn))
        sets: list[Any] = []
        params: list[Any] = []
        for key in ("display_name", "description", "url", "call_timeout_s", "max_calls_per_run",
                    "requires_approval", "is_enabled"):
            if key in changes and changes[key] is not None:
                sets.append(SQL("{} = %s").format(Identifier(key)))
                params.append(changes[key])
        if body.auth is not None:  # credentials are write-only: replacing them is the only way to change them
            sets += [SQL("auth_type = %s"), SQL("auth_enc = %s")]
            params += [body.auth.type, seal(deps, auth_headers(body.auth))]
        if sets:
            async with conn.transaction():
                await conn.execute(SQL("UPDATE mcp_servers SET {}, updated_at = now() WHERE id = %s").format(
                    SQL(", ").join(sets)), [*params, server_id])
                await audit(conn, user, "mcp.update", server_id, {k: v for k, v in changes.items() if k != "auth"})
        return present(await get_visible(conn, user, server_id))


@router.post("/{server_id}/refresh")
async def refresh_server(server_id: str, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        row = await get_visible(conn, user, server_id)
        if not can_edit(row, user):
            raise ApiError(403, "forbidden", "You cannot refresh this server")
        if row["scope"] != "builtin" and row["url"]:
            await validate_mcp_url(row["url"], await allowed_hosts(conn))  # re-checked: DNS may have changed
        spec = to_spec({**row, "allowed_tools": None}, deps.fernet_key)
        try:
            tools = await handshake(deps, spec, user)
        except ApiError as exc:
            await conn.execute("UPDATE mcp_servers SET status = %s, last_error = %s, last_checked_at = now() WHERE id = %s",
                               ("auth_failed" if exc.code == "mcp_auth_failed" else "unreachable", exc.message, server_id))
            raise
        await conn.execute("""UPDATE mcp_servers SET status = 'healthy', last_error = NULL, last_checked_at = now(),
                                  tools_cache = %s, tools_cache_at = now() WHERE id = %s""", (Jsonb(tools), server_id))
        return present(await get_visible(conn, user, server_id))


_TEST_CALLS: dict[str, list[float]] = {}
TEST_LIMIT, TEST_WINDOW_S, TEST_TIMEOUT_S = 10, 60, 15


def check_test_rate(user_id: str, now: float | None = None) -> None:
    now = time.monotonic() if now is None else now
    recent = [t for t in _TEST_CALLS.get(user_id, []) if now - t < TEST_WINDOW_S]
    if len(recent) >= TEST_LIMIT:
        raise ApiError(429, "rate_limited", "Too many test calls. Try again in a minute.")
    _TEST_CALLS[user_id] = [*recent, now]


@router.post("/{server_id}/test")
async def test_server(
    server_id: str, body: McpTestIn, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    check_test_rate(str(user["id"]))
    async with deps.pool.connection() as conn:
        row = await get_visible(conn, user, server_id)
        if not can_edit(row, user):
            raise ApiError(403, "forbidden", "You cannot test this server")
        if row["scope"] != "builtin" and row["url"]:
            await validate_mcp_url(row["url"], await allowed_hosts(conn))
        spec = to_spec({**row, "allowed_tools": None}, deps.fernet_key)
    token = sign_tool_token(deps.tool_token_secret, sub=str(user["id"]), run="test")
    ts = await build_mcp_toolset([spec], token)
    tool = next((t for t in ts.tools if t.metadata["mcp_tool"] == body.tool), None)
    if tool is None:
        raise ApiError(422, "mcp_unreachable" if spec.name in ts.unreachable else "validation_error",
                       "Server unreachable" if spec.name in ts.unreachable else f"Unknown tool {body.tool}")
    started = time.monotonic()
    try:
        result = await asyncio.wait_for(
            tool.ainvoke({"name": tool.name, "args": body.args, "id": "test", "type": "tool_call"}), TEST_TIMEOUT_S)
        failed = isinstance(result, ToolMessage) and result.status == "error"
        text = raw_text(result.content if isinstance(result, ToolMessage) else result)
        status = "error" if failed else "ok"
    except asyncio.TimeoutError:
        status, text = "timeout", f"No answer within {TEST_TIMEOUT_S}s"
    except Exception as exc:  # noqa: BLE001 - the Test button shows the failure instead of a 500
        status, text = "error", str(exc)
    duration = int((time.monotonic() - started) * 1000)
    async with deps.pool.connection() as conn:
        await audit(conn, user, "mcp.test", server_id, {"tool": body.tool, "status": status})
    return {"status": status, "summary": text[:300], "duration_ms": duration}


@router.put("/{server_id}/preference")
async def put_preference(
    server_id: str, body: McpPreferenceIn, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        await get_visible(conn, user, server_id)
        await conn.execute(
            """INSERT INTO user_mcp_preferences (user_id, mcp_server_id, is_enabled) VALUES (%s, %s, %s)
               ON CONFLICT (user_id, mcp_server_id) DO UPDATE SET is_enabled = EXCLUDED.is_enabled""",
            (user["id"], server_id, body.is_enabled))
    return {"is_enabled": body.is_enabled}


@persona_router.put("/{persona_id}/mcp-servers")
async def put_persona_servers(
    persona_id: str, body: PersonaMcpIn, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    async with deps.pool.connection() as conn, conn.transaction():
        cur = await conn.execute("SELECT owner_id FROM personas WHERE id = %s", (persona_id,))
        persona = await cur.fetchone()
        if persona is None or (str(persona["owner_id"]) != str(user["id"]) and user["role"] != "admin"):
            raise ApiError(404, "not_found", "Persona not found")
        for item in body.items:  # servers the caller cannot see are rejected, not silently dropped
            cur = await conn.execute(f"SELECT 1 FROM mcp_servers s WHERE s.id = %(id)s AND {VISIBLE}",
                                     {"id": item.server_id, "uid": user["id"]})
            if await cur.fetchone() is None:
                raise ApiError(403, "forbidden", "You cannot use one of those servers")
        await conn.execute("DELETE FROM persona_mcp_servers WHERE persona_id = %s", (persona_id,))
        for item in body.items:
            await conn.execute(
                """INSERT INTO persona_mcp_servers (persona_id, mcp_server_id, allowed_tools) VALUES (%s, %s, %s)
                   ON CONFLICT (persona_id, mcp_server_id) DO UPDATE SET allowed_tools = EXCLUDED.allowed_tools""",
                (persona_id, item.server_id, item.allowed_tools),
            )
        await audit(conn, user, "persona.mcp_servers", persona_id, {"count": len(body.items)})
    return {"items": [{"server_id": str(i.server_id), "allowed_tools": i.allowed_tools} for i in body.items]}


@persona_router.get("/{persona_id}/mcp-servers")
async def get_persona_servers(
    persona_id: str, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        cur = await conn.execute("SELECT owner_id FROM personas WHERE id = %s", (persona_id,))
        persona = await cur.fetchone()
        if persona is None or (str(persona["owner_id"]) != str(user["id"]) and user["role"] != "admin"):
            raise ApiError(404, "not_found", "Persona not found")
        cur = await conn.execute(
            "SELECT mcp_server_id, allowed_tools FROM persona_mcp_servers WHERE persona_id = %s", (persona_id,))
        rows = await cur.fetchall()
    return {"items": [{"server_id": str(r["mcp_server_id"]), "allowed_tools": r["allowed_tools"]} for r in rows]}
