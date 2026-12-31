"""Activity Feed API — personal user audit log and shared thread view.

Mirrors NTT_Data_Hackathon_27/backend/app/api/activity.py adapted for MOA's psycopg3 pool.

Endpoints:
  GET /activity                — the signed-in user's activity log (keyset-paginated)
  GET /shared/{token}          — read-only shared thread view (authenticated users)
  POST /activity               — internal helper: log_activity() used by other routes
"""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from app.core.deps import Deps, get_deps
from app.core.deps import current_user

log = logging.getLogger("moa.activity")
router = APIRouter(tags=["activity"])


# ---------------------------------------------------------------------------
# Internal helper — called by other API routes to record activity
# ---------------------------------------------------------------------------

async def log_activity(
    conn,
    user_id: str,
    action: str,
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
    details: Optional[dict] = None,
    request: Optional[Request] = None,
) -> None:
    """
    Insert a user_activity_log row. Silently ignores errors to never disrupt callers.
    """
    try:
        import json
        ip = None
        if request:
            forwarded = request.headers.get("x-forwarded-for")
            ip = forwarded.split(",")[0].strip() if forwarded else (
                request.client.host if request.client else None
            )
        await conn.execute(
            "INSERT INTO user_activity_log (user_id, action, entity_type, entity_id, details, ip_address) "
            "VALUES (%s, %s, %s, %s, %s::jsonb, %s)",
            (user_id, action, entity_type, entity_id, json.dumps(details or {}), ip),
        )
    except Exception:
        log.exception("log_activity_failed")


# ---------------------------------------------------------------------------
# GET /activity — user's own audit log
# ---------------------------------------------------------------------------

@router.get("/activity")
async def my_activity(
    limit: int = Query(25, ge=1, le=100),
    before: Optional[datetime] = Query(None, description="Return entries older than this timestamp"),
    action: Optional[str] = Query(None, max_length=60, description="Exact action filter"),
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    """Return the authenticated user's activity log, newest first, keyset-paginated."""
    uid = str(user.user_id)
    where = ["user_id = %s"]
    params: list = [uid]

    if before is not None:
        where.append("created_at < %s")
        params.append(before)
    if action:
        where.append("action = %s")
        params.append(action)

    # Fetch limit+1 to detect has_more
    params.append(limit + 1)

    async with deps.pool.connection() as conn:
        rows = await (await conn.execute(
            f"SELECT id, action, entity_type, entity_id, details, created_at "
            f"FROM user_activity_log WHERE {' AND '.join(where)} "
            f"ORDER BY created_at DESC LIMIT %s",
            params,
        )).fetchall()

    has_more = len(rows) > limit
    items = [dict(r) for r in rows[:limit]]
    for it in items:
        it["id"] = str(it["id"])
    next_before = items[-1]["created_at"].isoformat() if has_more and items else None

    return {"items": items, "has_more": has_more, "next_before": next_before}


# ---------------------------------------------------------------------------
# GET /shared/{token} — read-only shared thread view
# ---------------------------------------------------------------------------

def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


@router.get("/shared/{token}")
async def view_shared_thread(
    token: str,
    http_request: Request,
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    """
    Return the conversation for a shared thread token.
    Requires sign-in (employees / company users only).
    Records a view event in the activity log.
    """
    token_hash = _sha256(token)

    async with deps.pool.connection() as conn:
        row = await (await conn.execute(
            "SELECT t.id AS thread_id, t.title, t.archived_at, "
            "u.display_name AS owner_name "
            "FROM threads t "
            "LEFT JOIN users u ON u.id = t.user_id "
            "WHERE t.share_token_hash = %s AND t.archived_at IS NULL",
            (token_hash,),
        )).fetchone()

        if not row:
            raise HTTPException(
                status_code=404,
                detail={"code": "share_not_found", "message": "This link is invalid or has been revoked."},
            )

        thread_id = str(row["thread_id"])

        # Load message history from checkpointer
        messages: list[dict] = []
        try:
            # Attempt to read from stored messages table
            msg_rows = await (await conn.execute(
                "SELECT role, content FROM messages "
                "WHERE thread_id = %s AND status = 'complete' AND role IN ('user','assistant') "
                "ORDER BY created_at",
                (thread_id,),
            )).fetchall()
            messages = [{"role": r["role"], "content": r["content"]} for r in msg_rows]
        except Exception as exc:
            log.warning("shared_history_load_failed", extra={"error": str(exc)[:200]})

        # Log view event
        await log_activity(
            conn, str(user.user_id), "thread.view_shared",
            "thread", thread_id, {"title": row["title"]}, http_request,
        )

    return {
        "title": row["title"],
        "owner": row["owner_name"],
        "messages": messages,
    }
