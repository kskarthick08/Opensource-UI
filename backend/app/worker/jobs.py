"""Background jobs (doc 03, 3.12). Enqueued after a completed turn, so they never add latency to the stream."""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from app.api.memories import memory_enabled
from app.db.repo import memories as memories_repo
from app.db.repo import users as users_repo
from app.services.bus import user_channel

log = logging.getLogger("moa.jobs")


async def notify(ctx: dict[str, Any], user_id: Any, event: str, data: dict[str, Any]) -> None:
    """Publish an out-of-band event on the user's channel (GET /events). A missing bus or Redis outage is ignored."""
    bus = ctx.get("bus")
    if bus is not None:
        await bus.publish(user_channel(user_id), json.dumps({"event": event, **data}, default=str))

MAX_MEMORIES_PER_TURN = 3
DEFAULT_TITLE = "New chat"

MEMORY_PROMPT = """You extract durable facts about the USER from their message: stable preferences, background,
projects, constraints. Never include secrets, passwords, one-off task details, or anything that is not about the user.
Reply with ONLY a JSON array of at most 3 short strings. Reply [] when there is nothing worth remembering.
Already remembered (do not repeat): {existing}"""

TITLE_PROMPT = "Write a title of at most 6 words for this conversation. Reply with the title only, no quotes."


def parse_string_list(text: str) -> list[str]:
    """Tolerant parse of a JSON array of strings (models wrap it in prose or code fences)."""
    match = re.search(r"\[.*\]", text, re.DOTALL)
    if not match:
        return []
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []
    return [s.strip() for s in data if isinstance(s, str) and s.strip()][:MAX_MEMORIES_PER_TURN]


def clean_title(text: str) -> str:
    title = " ".join(text.strip().strip("\"'`*# ").split())
    return title[:80]


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    return "".join(b.get("text", "") for b in content if isinstance(b, dict))


async def memory_extract(ctx: dict[str, Any], message_id: str) -> int:
    """Save durable user facts from the user message behind `message_id`. Returns how many were saved."""
    async with ctx["pool"].connection() as conn:
        cur = await conn.execute(
            """SELECT m.status, m.thread_id, p.id AS user_message_id, p.content AS user_text,
                      t.user_id, t.is_temporary
                 FROM messages m JOIN messages p ON p.id = m.parent_id JOIN threads t ON t.id = m.thread_id
                WHERE m.id = %s AND p.role = 'user'""", (message_id,))
        row = await cur.fetchone()
        if row is None or row["status"] != "complete" or row["is_temporary"]:
            return 0
        user = await users_repo.get_by_id(conn, row["user_id"])
        if user is None or not memory_enabled(user):
            return 0
        existing = await memories_repo.recall(conn, row["user_id"], limit=20)

    llm = ctx["llm_factory"]("agent", {})
    reply = await llm.ainvoke([
        SystemMessage(MEMORY_PROMPT.format(existing=json.dumps(existing))),
        HumanMessage(row["user_text"][:4000]),  # the user's words only: tool output never reaches this job
    ])
    facts = parse_string_list(_text(reply.content))
    saved = 0
    added_rows: list[Any] = []
    async with ctx["pool"].connection() as conn, conn.transaction():
        for fact in facts:
            added = await memories_repo.add(
                conn, row["user_id"], fact[:1000], source_thread_id=row["thread_id"],
                source_message_id=row["user_message_id"])
            saved += 1 if added else 0
            if added:
                added_rows.append(added)
    for item in added_rows:
        if isinstance(item, dict):
            await notify(ctx, row["user_id"], "memory_saved", {
                "id": str(item.get("id")), "content": item.get("content"), "category": item.get("category"),
                "thread_id": str(row["thread_id"])})
    return saved


async def generate_title(ctx: dict[str, Any], thread_id: str) -> str | None:
    """Give an untitled thread a short title from its first exchange. Never overwrites a user-chosen title."""
    async with ctx["pool"].connection() as conn:
        cur = await conn.execute("SELECT title, title_is_auto, user_id FROM threads WHERE id = %s", (thread_id,))
        thread = await cur.fetchone()
        if thread is None or not thread["title_is_auto"] or thread["title"] != DEFAULT_TITLE:
            return None
        cur = await conn.execute(
            """SELECT role, content FROM messages WHERE thread_id = %s AND role IN ('user', 'assistant')
                  AND content <> '' ORDER BY created_at, sibling_index LIMIT 2""", (thread_id,))
        exchange = await cur.fetchall()
    if not exchange:
        return None
    transcript = "\n".join(f"{r['role']}: {r['content'][:600]}" for r in exchange)
    reply = await ctx["llm_factory"]("agent", {}).ainvoke([SystemMessage(TITLE_PROMPT), HumanMessage(transcript)])
    title = clean_title(_text(reply.content))
    if not title:
        return None
    async with ctx["pool"].connection() as conn:
        cur = await conn.execute(  # re-checked in SQL: the user may have renamed it while the LLM was running
            "UPDATE threads SET title = %s WHERE id = %s AND title_is_auto AND title = %s",
            (title, thread_id, DEFAULT_TITLE))
        changed = bool(cur.rowcount)
    if changed:
        await notify(ctx, thread["user_id"], "title", {"thread_id": str(thread_id), "title": title})
        await notify(ctx, thread["user_id"], "thread_updated", {"thread_id": str(thread_id)})
    return title if changed else None
