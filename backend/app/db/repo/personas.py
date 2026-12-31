"""Persona persistence (plain SQL). Visibility rules follow doc 05, 5.7."""
from __future__ import annotations

from typing import Any
from uuid import UUID

import psycopg
from psycopg.sql import SQL, Identifier
from psycopg.types.json import Jsonb

COLS = (
    "id, owner_id, name, description, icon, system_prompt, default_model, temperature, top_p, max_tokens, "
    "enabled_tools, conversation_starters, visibility, created_at, updated_at"
)
EDITABLE = {
    "name", "description", "icon", "system_prompt", "default_model", "temperature", "top_p", "max_tokens",
    "enabled_tools", "conversation_starters", "visibility",
}


def present(row: dict[str, Any], viewer_id: UUID | str) -> dict[str, Any]:
    """Hide the system prompt of someone else's non-public persona."""
    out = dict(row)
    out["is_owner"] = str(row["owner_id"]) == str(viewer_id) if row["owner_id"] else False
    if not out["is_owner"] and row["visibility"] != "public":
        out["system_prompt"] = ""
    for k in ("temperature", "top_p"):
        if out.get(k) is not None:
            out[k] = float(out[k])
    return out


async def create(conn: psycopg.AsyncConnection[Any], owner_id: UUID | str, data: dict[str, Any]) -> dict[str, Any]:
    cur = await conn.execute(
        f"""INSERT INTO personas (owner_id, name, description, icon, system_prompt, default_model, temperature,
                                  top_p, max_tokens, enabled_tools, conversation_starters, visibility)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::visibility) RETURNING {COLS}""",
        (owner_id, data["name"], data.get("description", ""), data.get("icon"), data.get("system_prompt", ""),
         data.get("default_model"), data.get("temperature"), data.get("top_p"), data.get("max_tokens"),
         data.get("enabled_tools", []), Jsonb(data.get("conversation_starters", [])),
         data.get("visibility", "private")),
    )
    return await cur.fetchone()  # type: ignore[return-value]


async def get_visible(
    conn: psycopg.AsyncConnection[Any], viewer_id: UUID | str, persona_id: UUID | str
) -> dict[str, Any] | None:
    """A persona the viewer may use: their own, a system persona, or one shared/public."""
    cur = await conn.execute(
        f"""SELECT {COLS} FROM personas
             WHERE id = %s AND (owner_id = %s OR owner_id IS NULL OR visibility IN ('shared', 'public'))""",
        (persona_id, viewer_id),
    )
    return await cur.fetchone()


async def list_visible(
    conn: psycopg.AsyncConnection[Any], viewer_id: UUID | str, scope: str = "all"
) -> list[dict[str, Any]]:
    where = {
        "mine": "owner_id = %(v)s",
        "shared": "owner_id IS DISTINCT FROM %(v)s AND visibility IN ('shared', 'public')",
        "all": "owner_id = %(v)s OR owner_id IS NULL OR visibility IN ('shared', 'public')",
    }[scope if scope in ("mine", "shared", "all") else "all"]
    cur = await conn.execute(f"SELECT {COLS} FROM personas WHERE {where} ORDER BY name", {"v": viewer_id})
    return await cur.fetchall()


async def update(
    conn: psycopg.AsyncConnection[Any], owner_id: UUID | str, persona_id: UUID | str, changes: dict[str, Any],
    *, is_admin: bool = False,
) -> dict[str, Any] | None:
    fields = {k: v for k, v in changes.items() if k in EDITABLE}
    if not fields:
        cur = await conn.execute(f"SELECT {COLS} FROM personas WHERE id = %s", (persona_id,))
        return await cur.fetchone()
    sets, params = [], []
    for k, v in fields.items():
        cast = "::visibility" if k == "visibility" else ""
        sets.append(SQL("{} = %s" + cast).format(Identifier(k)))
        params.append(Jsonb(v) if k == "conversation_starters" else v)
    owner_clause = SQL("") if is_admin else SQL(" AND owner_id = %s")
    query = SQL("UPDATE personas SET {}, updated_at = now() WHERE id = %s{} RETURNING " + COLS).format(
        SQL(", ").join(sets), owner_clause
    )
    args = [*params, persona_id] + ([] if is_admin else [owner_id])
    cur = await conn.execute(query, args)
    return await cur.fetchone()


async def delete(
    conn: psycopg.AsyncConnection[Any], owner_id: UUID | str, persona_id: UUID | str, *, is_admin: bool = False
) -> bool:
    if is_admin:
        cur = await conn.execute("DELETE FROM personas WHERE id = %s", (persona_id,))
    else:
        cur = await conn.execute("DELETE FROM personas WHERE id = %s AND owner_id = %s", (persona_id, owner_id))
    return cur.rowcount > 0


async def duplicate(
    conn: psycopg.AsyncConnection[Any], viewer_id: UUID | str, persona_id: UUID | str
) -> dict[str, Any] | None:
    src = await get_visible(conn, viewer_id, persona_id)
    if src is None:
        return None
    prompt = src["system_prompt"] if (str(src["owner_id"]) == str(viewer_id) or src["visibility"] == "public"
                                      or src["owner_id"] is None) else ""
    data = {**src, "name": f"{src['name']} (copy)", "system_prompt": prompt, "visibility": "private"}
    return await create(conn, viewer_id, data)
