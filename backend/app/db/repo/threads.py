"""Thread persistence (plain SQL, psycopg 3). Every lookup is scoped by user_id."""
from __future__ import annotations

from typing import Any
from uuid import UUID

import psycopg
from psycopg.sql import SQL, Identifier
from psycopg.types.json import Jsonb

THREAD_COLS = (
    "id, user_id, persona_id, title, title_is_auto, model, is_pinned, is_temporary, active_leaf_id, "
    "settings, archived_at, deleted_at, created_at, updated_at"
)
# Columns a client may change through PATCH. Anything else is rejected (allow-list, never user-supplied SQL).
PATCHABLE = {"title", "is_pinned", "active_leaf_id", "persona_id", "model", "settings"}


async def create_thread(
    conn: psycopg.AsyncConnection[Any],
    user_id: UUID | str,
    *,
    persona_id: UUID | str | None = None,
    model: str | None = None,
    is_temporary: bool = False,
    title: str | None = None,
) -> dict[str, Any]:
    cur = await conn.execute(
        f"""INSERT INTO threads (user_id, persona_id, model, is_temporary, title, title_is_auto)
            VALUES (%s, %s, %s, %s, COALESCE(%s, 'New chat'), %s)
            RETURNING {THREAD_COLS}""",
        (user_id, persona_id, model, is_temporary, title, title is None),
    )
    return await cur.fetchone()  # type: ignore[return-value]


async def get_owned_thread(
    conn: psycopg.AsyncConnection[Any],
    user_id: UUID | str,
    thread_id: UUID | str,
    *,
    include_deleted: bool = False,
    for_update: bool = False,
) -> dict[str, Any] | None:
    """The single entry point for fetching a thread by id: returns None for other users' threads."""
    sql = f"SELECT {THREAD_COLS} FROM threads WHERE id = %s AND user_id = %s"
    if not include_deleted:
        sql += " AND deleted_at IS NULL"
    if for_update:
        sql += " FOR UPDATE"
    cur = await conn.execute(sql, (thread_id, user_id))
    return await cur.fetchone()


async def list_threads(
    conn: psycopg.AsyncConnection[Any],
    user_id: UUID | str,
    *,
    limit: int = 50,
    cursor: str | None = None,
    q: str | None = None,
    pinned: bool | None = None,
    archived: bool = False,
) -> tuple[list[dict[str, Any]], str | None]:
    """Sidebar page ordered by is_pinned DESC, updated_at DESC. `cursor` is the last row's updated_at|id."""
    where = ["user_id = %s", "deleted_at IS NULL", "archived_at IS NOT NULL" if archived else "archived_at IS NULL"]
    params: list[Any] = [user_id]
    if pinned is not None:
        where.append("is_pinned = %s")
        params.append(pinned)
    if q:
        where.append("(title ILIKE %s OR EXISTS (SELECT 1 FROM messages m WHERE m.thread_id = threads.id "
                     "AND m.content_tsv @@ plainto_tsquery('simple', %s)))")
        params += [f"%{q}%", q]
    if cursor:
        updated_at, _, last_id = cursor.partition("|")
        where.append("(updated_at, id) < (%s::timestamptz, %s::uuid)")
        params += [updated_at, last_id]
    params.append(limit + 1)
    cur = await conn.execute(
        f"""SELECT {THREAD_COLS} FROM threads WHERE {' AND '.join(where)}
             ORDER BY is_pinned DESC, updated_at DESC, id DESC LIMIT %s""",
        params,
    )
    rows = await cur.fetchall()
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        last = rows[-1]
        next_cursor = f"{last['updated_at'].isoformat()}|{last['id']}"
    return rows, next_cursor


async def update_thread(
    conn: psycopg.AsyncConnection[Any],
    user_id: UUID | str,
    thread_id: UUID | str,
    changes: dict[str, Any],
    *,
    archived: bool | None = None,
) -> dict[str, Any] | None:
    """Apply an allow-listed partial update. Setting a title turns off auto-titling."""
    fields = {k: v for k, v in changes.items() if k in PATCHABLE}
    sets: list[Any] = []
    params: list[Any] = []
    for key, value in fields.items():
        sets.append(SQL("{} = %s").format(Identifier(key)))
        params.append(Jsonb(value) if key == "settings" else value)
    if "title" in fields:
        sets.append(SQL("title_is_auto = false"))
    if archived is not None:
        sets.append(SQL("archived_at = now()") if archived else SQL("archived_at = NULL"))
    if not sets:
        return await get_owned_thread(conn, user_id, thread_id)
    if "active_leaf_id" in fields and fields["active_leaf_id"] is not None:
        cur = await conn.execute(
            "SELECT 1 FROM messages WHERE id = %s AND thread_id = %s", (fields["active_leaf_id"], thread_id)
        )
        if not await cur.fetchone():
            raise ValueError("active_leaf_id does not belong to the thread")
    query = SQL("UPDATE threads SET {}, updated_at = now() WHERE id = %s AND user_id = %s AND deleted_at IS NULL "
                "RETURNING " + THREAD_COLS).format(SQL(", ").join(sets))
    cur = await conn.execute(query, [*params, thread_id, user_id])
    return await cur.fetchone()


async def set_active_leaf(
    conn: psycopg.AsyncConnection[Any], thread_id: UUID | str, leaf_id: UUID | str | None
) -> None:
    await conn.execute(
        "UPDATE threads SET active_leaf_id = %s, updated_at = now() WHERE id = %s", (leaf_id, thread_id)
    )


async def soft_delete(conn: psycopg.AsyncConnection[Any], user_id: UUID | str, thread_id: UUID | str) -> bool:
    cur = await conn.execute(
        "UPDATE threads SET deleted_at = now() WHERE id = %s AND user_id = %s AND deleted_at IS NULL",
        (thread_id, user_id),
    )
    return cur.rowcount > 0


async def restore(
    conn: psycopg.AsyncConnection[Any], user_id: UUID | str, thread_id: UUID | str
) -> dict[str, Any] | None:
    cur = await conn.execute(
        f"""UPDATE threads SET deleted_at = NULL, updated_at = now()
             WHERE id = %s AND user_id = %s AND deleted_at IS NOT NULL RETURNING {THREAD_COLS}""",
        (thread_id, user_id),
    )
    return await cur.fetchone()


async def search_messages(
    conn: psycopg.AsyncConnection[Any], user_id: UUID | str, q: str, limit: int = 20
) -> list[dict[str, Any]]:
    cur = await conn.execute(
        """SELECT m.thread_id, m.id AS message_id,
                  ts_headline('simple', m.content, plainto_tsquery('simple', %s),
                              'MaxFragments=1, MaxWords=24, MinWords=8') AS snippet,
                  ts_rank(m.content_tsv, plainto_tsquery('simple', %s)) AS rank
             FROM messages m JOIN threads t ON t.id = m.thread_id
            WHERE t.user_id = %s AND t.deleted_at IS NULL
              AND m.content_tsv @@ plainto_tsquery('simple', %s)
            ORDER BY rank DESC LIMIT %s""",
        (q, q, user_id, q, limit),
    )
    return await cur.fetchall()
