"""Long-term memory persistence (plain SQL). Writes are deduped by (user_id, content_hash)."""
from __future__ import annotations

import hashlib
import re
from typing import Any
from uuid import UUID

import psycopg

COLS = "id, content, category, is_enabled, source_thread_id, created_at, updated_at"


def content_hash(content: str) -> bytes:
    normalized = re.sub(r"\s+", " ", content.strip().lower())
    return hashlib.sha256(normalized.encode()).digest()


async def add(
    conn: psycopg.AsyncConnection[Any], user_id: UUID | str, content: str, category: str = "general",
    *, source_thread_id: UUID | str | None = None, source_message_id: UUID | str | None = None,
) -> dict[str, Any] | None:
    """Insert a memory. Returns None when an identical memory already exists."""
    cur = await conn.execute(
        f"""INSERT INTO user_memories (user_id, content, category, content_hash, source_thread_id, source_message_id)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (user_id, content_hash) DO NOTHING RETURNING {COLS}""",
        (user_id, content.strip(), category, content_hash(content), source_thread_id, source_message_id),
    )
    return await cur.fetchone()


async def list_for_user(
    conn: psycopg.AsyncConnection[Any], user_id: UUID | str, *, category: str | None = None,
    q: str | None = None, limit: int = 100,
) -> list[dict[str, Any]]:
    where, params = ["user_id = %s"], [user_id]
    if category:
        where.append("category = %s")
        params.append(category)
    if q:
        where.append("content ILIKE %s")
        params.append(f"%{q}%")
    params.append(limit)
    cur = await conn.execute(
        f"SELECT {COLS} FROM user_memories WHERE {' AND '.join(where)} ORDER BY created_at DESC LIMIT %s", params
    )
    return await cur.fetchall()


async def update(
    conn: psycopg.AsyncConnection[Any], user_id: UUID | str, memory_id: UUID | str, changes: dict[str, Any]
) -> dict[str, Any] | None:
    cur = await conn.execute(
        f"""UPDATE user_memories SET
                content      = COALESCE(%s, content),
                content_hash = CASE WHEN %s::text IS NULL THEN content_hash ELSE %s END,
                category     = COALESCE(%s, category),
                is_enabled   = COALESCE(%s, is_enabled),
                embedding    = CASE WHEN %s::text IS NULL THEN embedding ELSE NULL END,  -- re-embedded by the worker
                updated_at   = now()
             WHERE id = %s AND user_id = %s RETURNING {COLS}""",
        (changes.get("content"), changes.get("content"),
         content_hash(changes["content"]) if changes.get("content") else None,
         changes.get("category"), changes.get("is_enabled"), changes.get("content"), memory_id, user_id),
    )
    return await cur.fetchone()


async def delete(conn: psycopg.AsyncConnection[Any], user_id: UUID | str, memory_id: UUID | str) -> bool:
    cur = await conn.execute("DELETE FROM user_memories WHERE id = %s AND user_id = %s", (memory_id, user_id))
    return cur.rowcount > 0


async def delete_all(conn: psycopg.AsyncConnection[Any], user_id: UUID | str) -> int:
    cur = await conn.execute("DELETE FROM user_memories WHERE user_id = %s", (user_id,))
    return cur.rowcount


async def recall(conn: psycopg.AsyncConnection[Any], user_id: UUID | str, limit: int = 12) -> list[str]:
    """Most recent enabled memories. Relevance-based recall (embeddings) arrives with the worker."""
    cur = await conn.execute(
        "SELECT content FROM user_memories WHERE user_id = %s AND is_enabled ORDER BY updated_at DESC LIMIT %s",
        (user_id, limit),
    )
    return [r["content"] for r in await cur.fetchall()]
