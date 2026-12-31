"""Admin endpoints (doc 05, 5.12). Every route requires role=admin, and every write inserts an audit row
in the same transaction."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Response
from psycopg.sql import SQL, Identifier
from psycopg.types.json import Jsonb

from app.api.schemas import (
    AdminUserPatch, EndpointIn, EndpointPatch, ModelIn, ModelPatch, ModelPermissionsIn, SettingIn,
)
from app.core import crypto
from app.core.deps import Deps, get_deps, require_admin
from app.core.errors import ApiError
from app.db.pool import ping

router = APIRouter(prefix="/admin")

# Gemini names offered to the admin picker. Vertex AI has no reliable list call, so this is curated.
VERTEX_MODELS = [
    {"upstream_name": "gemini-2.5-flash", "suggested_capabilities": {"vision": True, "reasoning": True, "tools": True}},
    {"upstream_name": "gemini-2.5-pro", "suggested_capabilities": {"vision": True, "reasoning": True, "tools": True}},
    {"upstream_name": "gemini-2.5-flash-lite", "suggested_capabilities": {"vision": True, "reasoning": False, "tools": True}},
]
SECRET_SETTINGS = {"mcp_credentials"}  # keys whose values are masked in responses


async def audit(conn: Any, actor: dict[str, Any], action: str, target: str | None, detail: dict[str, Any] | None = None) -> None:
    await conn.execute(
        "INSERT INTO audit_log (actor_id, action, target, detail) VALUES (%s, %s, %s, %s)",
        (actor["id"], action, target, Jsonb(detail or {})),
    )


async def _admin_count(conn: Any) -> int:
    cur = await conn.execute("SELECT count(*) AS n FROM users WHERE role = 'admin' AND is_active")
    return (await cur.fetchone())["n"]


# ---- users ---------------------------------------------------------------------------------------
@router.get("/users")
async def list_users(
    q: str | None = None, limit: int = Query(50, ge=1, le=200),
    _: dict = Depends(require_admin), deps: Deps = Depends(get_deps),
) -> dict[str, Any]:
    where, params = "TRUE", []
    if q:
        where, params = "(email ILIKE %s OR display_name ILIKE %s)", [f"%{q}%", f"%{q}%"]
    async with deps.pool.connection() as conn:
        cur = await conn.execute(
            f"""SELECT id, email, display_name, role, is_active, last_login_at FROM users
                 WHERE {where} ORDER BY created_at DESC LIMIT %s""", [*params, limit])
        return {"items": await cur.fetchall()}


@router.patch("/users/{user_id}")
async def patch_user(
    user_id: str, body: AdminUserPatch, actor: dict = Depends(require_admin), deps: Deps = Depends(get_deps),
) -> dict[str, Any]:
    async with deps.pool.connection() as conn, conn.transaction():
        cur = await conn.execute("SELECT id, role, is_active FROM users WHERE id = %s FOR UPDATE", (user_id,))
        target = await cur.fetchone()
        if target is None:
            raise ApiError(404, "not_found", "User not found")
        demoting = target["role"] == "admin" and (body.role == "user" or body.is_active is False)
        if demoting and await _admin_count(conn) <= 1:
            raise ApiError(409, "conflict", "Cannot demote or deactivate the last admin")
        cur = await conn.execute(
            """UPDATE users SET role = COALESCE(%s::user_role, role), is_active = COALESCE(%s, is_active),
                                updated_at = now() WHERE id = %s
               RETURNING id, email, display_name, role, is_active, last_login_at""",
            (body.role, body.is_active, user_id))
        row = await cur.fetchone()
        if body.is_active is False:  # a deactivated account loses every session
            await conn.execute("UPDATE refresh_tokens SET revoked_at = now() WHERE user_id = %s AND revoked_at IS NULL", (user_id,))
        await audit(conn, actor, "user.update", user_id, body.model_dump(exclude_unset=True))
        return row  # type: ignore[return-value]


@router.delete("/users/{user_id}", status_code=204)
async def delete_user(user_id: str, actor: dict = Depends(require_admin), deps: Deps = Depends(get_deps)) -> Response:
    async with deps.pool.connection() as conn, conn.transaction():
        cur = await conn.execute("SELECT role FROM users WHERE id = %s FOR UPDATE", (user_id,))
        target = await cur.fetchone()
        if target is None:
            raise ApiError(404, "not_found", "User not found")
        if target["role"] == "admin" and await _admin_count(conn) <= 1:
            raise ApiError(409, "conflict", "Cannot delete the last admin")
        await conn.execute("DELETE FROM users WHERE id = %s", (user_id,))
        await audit(conn, actor, "user.delete", user_id)
    return Response(status_code=204)


# ---- LLM endpoints -------------------------------------------------------------------------------
ENDPOINT_COLS = "id, name, provider, base_url, config, is_enabled, (api_key_enc IS NOT NULL) AS has_api_key"


def _validate_endpoint(provider: str, base_url: str | None) -> None:
    if provider == "openai_compatible" and not base_url:
        raise ApiError(422, "validation_error", "openai_compatible endpoints require base_url")
    if provider == "vertex_ai" and base_url:
        raise ApiError(422, "validation_error", "vertex_ai endpoints must not set base_url")


@router.get("/endpoints")
async def list_endpoints(_: dict = Depends(require_admin), deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        cur = await conn.execute(f"SELECT {ENDPOINT_COLS} FROM llm_endpoints ORDER BY name")
        return {"items": await cur.fetchall()}


@router.post("/endpoints", status_code=201)
async def create_endpoint(
    body: EndpointIn, actor: dict = Depends(require_admin), deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    _validate_endpoint(body.provider, body.base_url)
    enc = crypto.encrypt(deps.fernet_key, body.api_key) if body.api_key else None
    async with deps.pool.connection() as conn, conn.transaction():
        cur = await conn.execute(
            f"""INSERT INTO llm_endpoints (name, provider, base_url, config, api_key_enc)
                VALUES (%s, %s, %s, %s, %s) ON CONFLICT (name) DO NOTHING RETURNING {ENDPOINT_COLS}""",
            (body.name, body.provider, body.base_url, Jsonb(body.config), enc))
        row = await cur.fetchone()
        if row is None:
            raise ApiError(409, "conflict", "An endpoint with that name exists")
        await audit(conn, actor, "endpoint.create", str(row["id"]), {"name": body.name, "provider": body.provider})
        return row


@router.patch("/endpoints/{endpoint_id}")
async def patch_endpoint(
    endpoint_id: str, body: EndpointPatch, actor: dict = Depends(require_admin), deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    changes = body.model_dump(exclude_unset=True)
    sets, params = [], []
    for key in ("name", "base_url", "is_enabled"):
        if key in changes:
            sets.append(SQL("{} = %s").format(Identifier(key)))
            params.append(changes[key])
    if "config" in changes and changes["config"] is not None:
        sets.append(SQL("config = %s"))
        params.append(Jsonb(changes["config"]))
    if changes.get("api_key"):
        sets.append(SQL("api_key_enc = %s"))
        params.append(crypto.encrypt(deps.fernet_key, changes["api_key"]))  # replaces the old key
    async with deps.pool.connection() as conn, conn.transaction():
        if not sets:
            cur = await conn.execute(f"SELECT {ENDPOINT_COLS} FROM llm_endpoints WHERE id = %s", (endpoint_id,))
        else:
            query = SQL("UPDATE llm_endpoints SET {} WHERE id = %s RETURNING " + ENDPOINT_COLS).format(SQL(", ").join(sets))
            cur = await conn.execute(query, [*params, endpoint_id])
        row = await cur.fetchone()
        if row is None:
            raise ApiError(404, "not_found", "Endpoint not found")
        await audit(conn, actor, "endpoint.update", endpoint_id, {k: v for k, v in changes.items() if k != "api_key"})
        return row


@router.delete("/endpoints/{endpoint_id}", status_code=204)
async def delete_endpoint(endpoint_id: str, actor: dict = Depends(require_admin), deps: Deps = Depends(get_deps)) -> Response:
    async with deps.pool.connection() as conn, conn.transaction():
        cur = await conn.execute("SELECT 1 FROM models WHERE endpoint_id = %s LIMIT 1", (endpoint_id,))
        if await cur.fetchone():
            raise ApiError(409, "conflict", "Models still reference this endpoint")
        cur = await conn.execute("DELETE FROM llm_endpoints WHERE id = %s", (endpoint_id,))
        if cur.rowcount == 0:
            raise ApiError(404, "not_found", "Endpoint not found")
        await audit(conn, actor, "endpoint.delete", endpoint_id)
    return Response(status_code=204)


@router.post("/endpoints/{endpoint_id}/discover")
async def discover_models(
    endpoint_id: str, _: dict = Depends(require_admin), deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        cur = await conn.execute(
            "SELECT provider, base_url, api_key_enc FROM llm_endpoints WHERE id = %s", (endpoint_id,))
        ep = await cur.fetchone()
    if ep is None:
        raise ApiError(404, "not_found", "Endpoint not found")
    if ep["provider"] == "vertex_ai":
        return {"models": VERTEX_MODELS}  # no reliable list call on Vertex AI: curated picker
    import httpx

    key = crypto.decrypt(deps.fernet_key, ep["api_key_enc"]) if ep["api_key_enc"] else None
    try:
        async with httpx.AsyncClient(timeout=10) as http:
            r = await http.get(f"{ep['base_url'].rstrip('/')}/models",
                               headers={"Authorization": f"Bearer {key}"} if key else {})
            r.raise_for_status()
    except httpx.HTTPError as exc:
        raise ApiError(502, "upstream_unavailable", f"Could not list models: {exc}") from exc
    items = r.json().get("data", [])
    return {"models": [{"upstream_name": m.get("id"), "suggested_capabilities": {}} for m in items if m.get("id")]}


# ---- models --------------------------------------------------------------------------------------
MODEL_COLS = ("id, alias, endpoint_id, upstream_name, display_name, supports_vision, supports_reasoning, "
              "supports_tools, context_window, reasoning_format, is_enabled, visibility, sort_order")


@router.get("/models")
async def list_admin_models(_: dict = Depends(require_admin), deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        cur = await conn.execute(f"SELECT {MODEL_COLS} FROM models ORDER BY sort_order, display_name")
        return {"items": await cur.fetchall()}


@router.post("/models", status_code=201)
async def create_model(
    body: ModelIn, actor: dict = Depends(require_admin), deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    async with deps.pool.connection() as conn, conn.transaction():
        cur = await conn.execute("SELECT 1 FROM llm_endpoints WHERE id = %s", (body.endpoint_id,))
        if await cur.fetchone() is None:
            raise ApiError(422, "validation_error", "Unknown endpoint_id")
        cur = await conn.execute(
            f"""INSERT INTO models (alias, endpoint_id, upstream_name, display_name, supports_vision,
                    supports_reasoning, supports_tools, context_window, reasoning_format, visibility, sort_order)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (alias) DO NOTHING RETURNING {MODEL_COLS}""",
            (body.alias, body.endpoint_id, body.upstream_name, body.display_name, body.supports_vision,
             body.supports_reasoning, body.supports_tools, body.context_window, body.reasoning_format,
             body.visibility, body.sort_order))
        row = await cur.fetchone()
        if row is None:
            raise ApiError(409, "conflict", "A model with that alias exists")
        await audit(conn, actor, "model.create", body.alias)
        return row


@router.patch("/models/{model_id}")
async def patch_model(
    model_id: str, body: ModelPatch, actor: dict = Depends(require_admin), deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    changes = body.model_dump(exclude_unset=True)
    async with deps.pool.connection() as conn, conn.transaction():
        if changes:
            sets = [SQL("{} = %s").format(Identifier(k)) for k in changes]
            query = SQL("UPDATE models SET {} WHERE id = %s RETURNING " + MODEL_COLS).format(SQL(", ").join(sets))
            cur = await conn.execute(query, [*changes.values(), model_id])
        else:
            cur = await conn.execute(f"SELECT {MODEL_COLS} FROM models WHERE id = %s", (model_id,))
        row = await cur.fetchone()
        if row is None:
            raise ApiError(404, "not_found", "Model not found")
        await audit(conn, actor, "model.update", row["alias"], changes)
        return row


@router.put("/models/{model_id}/permissions")
async def put_model_permissions(
    model_id: str, body: ModelPermissionsIn, actor: dict = Depends(require_admin), deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    async with deps.pool.connection() as conn, conn.transaction():
        cur = await conn.execute("SELECT alias FROM models WHERE id = %s", (model_id,))
        model = await cur.fetchone()
        if model is None:
            raise ApiError(404, "not_found", "Model not found")
        await conn.execute("DELETE FROM model_permissions WHERE model_id = %s", (model_id,))
        for uid in dict.fromkeys(body.user_ids):
            await conn.execute(
                "INSERT INTO model_permissions (model_id, user_id) SELECT %s, id FROM users WHERE id = %s",
                (model_id, uid))
        await audit(conn, actor, "model.permissions", model["alias"], {"user_ids": [str(u) for u in body.user_ids]})
    return {"user_ids": [str(u) for u in body.user_ids]}


@router.delete("/models/{model_id}", status_code=204)
async def delete_model(model_id: str, actor: dict = Depends(require_admin), deps: Deps = Depends(get_deps)) -> Response:
    async with deps.pool.connection() as conn, conn.transaction():
        cur = await conn.execute("DELETE FROM models WHERE id = %s RETURNING alias", (model_id,))
        row = await cur.fetchone()
        if row is None:
            raise ApiError(404, "not_found", "Model not found")
        await audit(conn, actor, "model.delete", row["alias"])
    return Response(status_code=204)


# ---- settings ------------------------------------------------------------------------------------
@router.get("/settings")
async def list_settings(_: dict = Depends(require_admin), deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        cur = await conn.execute("SELECT key, value, is_secret FROM app_settings ORDER BY key")
        rows = await cur.fetchall()
    for r in rows:
        if r["is_secret"] or r["key"] in SECRET_SETTINGS:
            r["value"] = "********"
    return {"items": rows}


@router.put("/settings/{key}")
async def put_setting(
    key: str, body: SettingIn, actor: dict = Depends(require_admin), deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    if not key or len(key) > 80 or not all(c.isalnum() or c in "_." for c in key):
        raise ApiError(422, "validation_error", "Invalid setting key")
    secret = key in SECRET_SETTINGS
    async with deps.pool.connection() as conn, conn.transaction():
        await conn.execute(
            """INSERT INTO app_settings (key, value, is_secret, updated_by) VALUES (%s, %s, %s, %s)
               ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_by = EXCLUDED.updated_by,
                                               updated_at = now()""",
            (key, Jsonb(body.value), secret, actor["id"]))
        await audit(conn, actor, "settings.update", key, {} if secret else {"value": body.value})
    return {"key": key, "value": "********" if secret else body.value, "is_secret": secret}


# ---- usage, audit, health ------------------------------------------------------------------------
@router.get("/usage")
async def usage(
    group_by: str = Query("day", pattern="^(user|model|day)$"), days: int = Query(30, ge=1, le=365),
    _: dict = Depends(require_admin), deps: Deps = Depends(get_deps),
) -> dict[str, Any]:
    bucket = {"user": "user_id::text", "model": "model_alias", "day": "date_trunc('day', created_at)::date::text"}[group_by]
    async with deps.pool.connection() as conn:
        cur = await conn.execute(
            f"""SELECT {bucket} AS bucket, sum(prompt_tokens)::bigint AS prompt_tokens,
                       sum(completion_tokens)::bigint AS completion_tokens,
                       sum(reasoning_tokens)::bigint AS reasoning_tokens, count(*) AS requests,
                       count(*) FILTER (WHERE status <> 'ok') AS errors,
                       percentile_cont(0.5) WITHIN GROUP (ORDER BY ttft_ms) AS p50_ttft_ms
                  FROM usage_events WHERE created_at > now() - make_interval(days => %s)
                 GROUP BY 1 ORDER BY 1""", (days,))
        series = await cur.fetchall()
    totals = {k: sum(int(s[k] or 0) for s in series) for k in ("prompt_tokens", "completion_tokens", "requests", "errors")}
    return {"series": series, "totals": totals}


@router.get("/audit")
async def audit_log(
    action: str | None = None, limit: int = Query(100, ge=1, le=500),
    _: dict = Depends(require_admin), deps: Deps = Depends(get_deps),
) -> dict[str, Any]:
    where, params = ("action = %s", [action]) if action else ("TRUE", [])
    async with deps.pool.connection() as conn:
        cur = await conn.execute(
            f"SELECT id, actor_id, action, target, detail, created_at FROM audit_log WHERE {where} "
            "ORDER BY id DESC LIMIT %s", [*params, limit])
        return {"items": await cur.fetchall()}


@router.get("/health")
async def health(_: dict = Depends(require_admin), deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        cur = await conn.execute("SELECT name, provider, is_enabled FROM llm_endpoints ORDER BY name")
        endpoints = await cur.fetchall()
        cur = await conn.execute("SELECT name, scope, status, is_enabled, jsonb_array_length(tools_cache) AS tool_count FROM mcp_servers")
        servers = await cur.fetchall()
    return {"db": await ping(deps.pool), "endpoints": endpoints, "mcp_servers": servers}
