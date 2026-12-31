"""LangGraph Store — Postgres-backed long-term memory per user.

Mirrors NTT_Data_Hackathon_27/backend/app/graph/store.py.
Provides simple read/write helpers on top of the langgraph_store table (migration 0008).

The namespace scheme is: "users/{user_id}/{category}"
Key is an arbitrary string (e.g. "turn_<thread_id>", "facts", "preferences").
"""
from __future__ import annotations

import json
import logging
from typing import Any, Optional

log = logging.getLogger("moa.graph.store")

# ---------------------------------------------------------------------------
# Namespace helpers
# ---------------------------------------------------------------------------

def _ns(user_id: str, category: str = "facts") -> str:
    return f"users/{user_id}/{category}"


# ---------------------------------------------------------------------------
# Read long-term memory
# ---------------------------------------------------------------------------

async def read_long_term_memory(
    conn,
    user_id: str,
    category: str = "facts",
    key: Optional[str] = None,
) -> dict[str, Any]:
    """
    Read all LTM entries for a user (optionally filtered by key).
    Returns a dict of key → value.
    """
    ns = _ns(user_id, category)
    try:
        if key:
            row = await (await conn.execute(
                "SELECT key, value FROM langgraph_store WHERE namespace = %s AND key = %s",
                (ns, key),
            )).fetchone()
            return {row["key"]: row["value"]} if row else {}
        else:
            rows = await (await conn.execute(
                "SELECT key, value FROM langgraph_store WHERE namespace = %s ORDER BY updated_at DESC LIMIT 100",
                (ns,),
            )).fetchall()
            return {r["key"]: r["value"] for r in rows}
    except Exception as exc:
        log.warning("read_long_term_memory_failed", extra={"user_id": user_id, "error": str(exc)[:200]})
        return {}


# ---------------------------------------------------------------------------
# Write long-term memory
# ---------------------------------------------------------------------------

async def write_long_term_memory(
    conn,
    user_id: str,
    *,
    category: str = "facts",
    key: str,
    value: dict[str, Any],
) -> None:
    """
    Upsert a single LTM entry for a user.
    """
    ns = _ns(user_id, category)
    try:
        await conn.execute(
            "INSERT INTO langgraph_store (namespace, key, value, updated_at) "
            "VALUES (%s, %s, %s::jsonb, now()) "
            "ON CONFLICT (namespace, key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()",
            (ns, key, json.dumps(value)),
        )
    except Exception as exc:
        log.warning("write_long_term_memory_failed", extra={"user_id": user_id, "key": key, "error": str(exc)[:200]})


# ---------------------------------------------------------------------------
# Delete long-term memory
# ---------------------------------------------------------------------------

async def delete_long_term_memory(conn, user_id: str, *, category: str = "facts", key: str) -> None:
    """Delete a single LTM entry."""
    ns = _ns(user_id, category)
    try:
        await conn.execute(
            "DELETE FROM langgraph_store WHERE namespace = %s AND key = %s", (ns, key)
        )
    except Exception as exc:
        log.warning("delete_long_term_memory_failed", extra={"user_id": user_id, "key": key, "error": str(exc)[:200]})


# ---------------------------------------------------------------------------
# Format LTM for prompt injection
# ---------------------------------------------------------------------------

def format_ltm_for_prompt(ltm: dict[str, Any], max_chars: int = 500) -> str:
    """
    Format long-term memory dict as a compact text block for injection into LLM prompts.
    """
    if not ltm:
        return "None"
    parts = []
    total = 0
    for key, value in ltm.items():
        entry = f"[{key}]: {json.dumps(value, default=str)}"
        if total + len(entry) > max_chars:
            break
        parts.append(entry)
        total += len(entry)
    return "\n".join(parts) if parts else "None"
