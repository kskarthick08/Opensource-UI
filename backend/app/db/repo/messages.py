"""Message tree persistence (plain SQL, psycopg 3). Functions take a connection and never open their own."""
from __future__ import annotations

from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

ACTIVE_PATH_SQL = """
WITH RECURSIVE path AS (
    SELECT m.*, 0 AS depth FROM messages m WHERE m.id = %(leaf)s AND m.thread_id = %(thread)s
    UNION ALL
    SELECT p.*, path.depth + 1
      FROM messages p JOIN path ON p.id = path.parent_id AND p.thread_id = path.thread_id
)
SELECT id, thread_id, parent_id, sibling_index, role, status, content, attachments, model, created_at
  FROM path ORDER BY depth DESC
"""

TREE_SQL = """
SELECT id, thread_id, parent_id, sibling_index, role, status, content, thinking_content, mcp_tool_calls,
       agent_steps, citations, artifacts, attachments, model, usage, finish_reason, error, feedback, created_at
  FROM messages WHERE thread_id = %s ORDER BY created_at, sibling_index
"""

PERSIST_SQL = """
UPDATE messages SET
    content = %(content)s, thinking_content = %(thinking_content)s,
    agent_steps = %(agent_steps)s, mcp_tool_calls = %(mcp_tool_calls)s,
    citations = %(citations)s, artifacts = %(artifacts)s, usage = %(usage)s,
    status = %(status)s::message_status, finish_reason = %(finish_reason)s, error = %(error)s,
    updated_at = now()
WHERE id = %(id)s
"""


async def add_child(
    conn: psycopg.AsyncConnection[Any],
    *,
    thread_id: UUID | str,
    parent_id: UUID | str | None,
    role: str,
    content: str = "",
    model: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
    status: str = "complete",
) -> dict[str, Any]:
    """Insert a node as the next sibling under `parent_id`. Safe under concurrent writers."""
    for attempt in (0, 1):  # one retry on a sibling_index race
        try:
            async with conn.transaction():  # becomes a SAVEPOINT when already inside a transaction
                await conn.execute("SELECT 1 FROM threads WHERE id = %s FOR UPDATE", (thread_id,))
                cur = await conn.execute(
                    """SELECT COALESCE(MAX(sibling_index), -1) + 1 AS idx
                         FROM messages
                        WHERE thread_id = %s AND parent_id IS NOT DISTINCT FROM %s""",
                    (thread_id, parent_id),
                )
                idx = (await cur.fetchone())["idx"]  # type: ignore[index]
                cur = await conn.execute(
                    """INSERT INTO messages (thread_id, parent_id, sibling_index, role, status, content, model, attachments)
                       VALUES (%s, %s, %s, %s::message_role, %s::message_status, %s, %s, %s)
                       RETURNING *""",
                    (thread_id, parent_id, idx, role, status, content, model, Jsonb(attachments or [])),
                )
                return await cur.fetchone()  # type: ignore[return-value]
        except psycopg.errors.UniqueViolation:
            if attempt == 1:
                raise
    raise RuntimeError("unreachable")


async def get_message(conn: psycopg.AsyncConnection[Any], message_id: UUID | str) -> dict[str, Any] | None:
    cur = await conn.execute("SELECT * FROM messages WHERE id = %s", (message_id,))
    return await cur.fetchone()


async def get_owned_message(
    conn: psycopg.AsyncConnection[Any], message_id: UUID | str, user_id: UUID | str
) -> dict[str, Any] | None:
    """The message, only if its thread belongs to the user and is not deleted."""
    cur = await conn.execute(
        """SELECT m.* FROM messages m JOIN threads t ON t.id = m.thread_id
            WHERE m.id = %s AND t.user_id = %s AND t.deleted_at IS NULL""",
        (message_id, user_id),
    )
    return await cur.fetchone()


async def load_active_path(
    conn: psycopg.AsyncConnection[Any], thread_id: UUID | str, leaf_id: UUID | str
) -> list[dict[str, Any]]:
    cur = await conn.execute(ACTIVE_PATH_SQL, {"leaf": leaf_id, "thread": thread_id})
    return await cur.fetchall()


async def load_tree(conn: psycopg.AsyncConnection[Any], thread_id: UUID | str) -> list[dict[str, Any]]:
    cur = await conn.execute(TREE_SQL, (thread_id,))
    return await cur.fetchall()


async def persist_run(
    conn: psycopg.AsyncConnection[Any],
    message_id: UUID | str,
    snapshot: dict[str, Any],
    status: str,
    finish_reason: str | None,
    error: str | None,
) -> None:
    """Write what the user saw to the assistant row. Idempotent. Bumps the thread's updated_at."""
    params = {
        "id": message_id,
        "content": snapshot["content"],
        "thinking_content": snapshot["thinking_content"],
        "agent_steps": Jsonb(snapshot["agent_steps"]),
        "mcp_tool_calls": Jsonb(snapshot["mcp_tool_calls"]),
        "citations": Jsonb(snapshot["citations"]),
        "artifacts": Jsonb(snapshot["artifacts"]),
        "usage": Jsonb(snapshot["usage"]),
        "status": status,
        "finish_reason": finish_reason,
        "error": error,
    }
    async with conn.transaction():
        await conn.execute(PERSIST_SQL, params)
        await conn.execute(
            "UPDATE threads SET updated_at = now() WHERE id = (SELECT thread_id FROM messages WHERE id = %s)",
            (message_id,),
        )


async def delete_subtree(
    conn: psycopg.AsyncConnection[Any], message_id: UUID | str
) -> tuple[UUID | None, UUID | None]:
    """Delete a node (the composite FK cascades to its subtree). Returns (thread_id, new_active_leaf)."""
    async with conn.transaction():
        cur = await conn.execute("SELECT thread_id, parent_id FROM messages WHERE id = %s", (message_id,))
        row = await cur.fetchone()
        if not row:
            return None, None
        thread_id, parent_id = row["thread_id"], row["parent_id"]
        await conn.execute("DELETE FROM messages WHERE id = %s", (message_id,))
        # fall back to the newest remaining sibling's deepest-selected leaf, or the parent
        cur = await conn.execute(
            """SELECT id FROM messages WHERE thread_id = %s AND parent_id IS NOT DISTINCT FROM %s
                ORDER BY sibling_index DESC LIMIT 1""",
            (thread_id, parent_id),
        )
        sib = await cur.fetchone()
        new_leaf = sib["id"] if sib else parent_id
        await conn.execute("UPDATE threads SET active_leaf_id = %s, updated_at = now() WHERE id = %s", (new_leaf, thread_id))
        return thread_id, new_leaf


async def set_feedback(
    conn: psycopg.AsyncConnection[Any], message_id: UUID | str, feedback: int, comment: str | None
) -> None:
    value = feedback if feedback in (-1, 1) else None
    await conn.execute(
        "UPDATE messages SET feedback = %s, feedback_comment = %s, updated_at = now() WHERE id = %s",
        (value, comment, message_id),
    )


INTERRUPT_TTL_S = 24 * 3600  # an unanswered approval expires after 24 h


async def reap_orphans(conn: psycopg.AsyncConnection[Any], older_than_s: int = 300) -> int:
    """Mark messages stuck in 'streaming' (API died mid-stream) as error. Returns the number reaped.

    Runs paused on an interrupt (waiting for the user) are not orphans: they are left alone until they expire,
    then marked aborted.
    """
    cur = await conn.execute(
        """UPDATE messages SET status = 'error', error = 'interrupted', finish_reason = 'error', updated_at = now()
            WHERE status = 'streaming' AND finish_reason IS DISTINCT FROM 'interrupt'
              AND updated_at < now() - make_interval(secs => %s)""",
        (older_than_s,),
    )
    reaped = cur.rowcount
    cur = await conn.execute(
        """UPDATE messages SET status = 'aborted', finish_reason = 'aborted', updated_at = now()
            WHERE status = 'streaming' AND finish_reason = 'interrupt'
              AND updated_at < now() - make_interval(secs => %s)""",
        (INTERRUPT_TTL_S,),
    )
    return reaped + cur.rowcount


async def mark_resuming(conn: psycopg.AsyncConnection[Any], message_id: UUID | str) -> bool:
    """Atomically claim a paused message for resume. False if it is not paused (double click, stale client)."""
    cur = await conn.execute(
        """UPDATE messages SET finish_reason = NULL, updated_at = now()
            WHERE id = %s AND status = 'streaming' AND finish_reason = 'interrupt'""",
        (message_id,),
    )
    return cur.rowcount == 1
