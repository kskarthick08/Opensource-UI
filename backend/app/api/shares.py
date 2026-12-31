"""Thread sharing (doc 05, 5.4): a read-only snapshot of the active path behind an unguessable link.

The snapshot is copied at share time and holds only what a reader needs: role, text, citations and artifact metadata.
Object keys, attachments, thinking and tool traces are never included. Revoking or expiring the link ends access.
"""
from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from app.core.deps import Deps, current_user, get_deps, rate_limit
from app.core.errors import ApiError
from app.db.repo import messages as msgs
from app.db.repo import threads as thr

router = APIRouter()
MAX_SHARE_MESSAGES = 500


class ShareIn(BaseModel):
    expires_in_days: int | None = Field(default=None, ge=1, le=365)


def snapshot_message(row: dict[str, Any]) -> dict[str, Any]:
    arts = [{k: a.get(k) for k in ("id", "type", "title", "language", "content") if k in a}
            for a in (row.get("artifacts") or []) if a.get("content") is not None]  # inline text artifacts only
    return {"role": row["role"], "content": row.get("content") or "", "citations": row.get("citations") or [],
            "artifacts": arts, "model": row.get("model"),
            "created_at": row["created_at"].isoformat() if row.get("created_at") else None}


@router.post("/threads/{thread_id}/share", status_code=201, dependencies=[Depends(rate_limit("share", 20))])
async def create_share(thread_id: str, body: ShareIn, user: dict = Depends(current_user),
                       deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    try:
        tid = str(uuid.UUID(thread_id))
    except ValueError:
        raise ApiError(404, "not_found", "Thread not found") from None
    async with deps.pool.connection() as conn, conn.transaction():
        thread = await thr.get_owned_thread(conn, user["id"], tid)
        if thread is None:
            raise ApiError(404, "not_found", "Thread not found")
        if thread.get("is_temporary"):
            raise ApiError(422, "validation_error", "Temporary chats cannot be shared")
        if not thread.get("active_leaf_id"):
            raise ApiError(422, "validation_error", "There is nothing to share yet")
        rows = await msgs.load_active_path(conn, tid, thread["active_leaf_id"])
        path = [snapshot_message(r) for r in rows if r["role"] in ("user", "assistant")][-MAX_SHARE_MESSAGES:]
        token = secrets.token_urlsafe(24)
        expires = datetime.now(UTC) + timedelta(days=body.expires_in_days) if body.expires_in_days else None
        await conn.execute(
            """INSERT INTO thread_shares (token, thread_id, user_id, title, snapshot, expires_at)
               VALUES (%s, %s, %s, %s, %s, %s)""",
            (token, tid, user["id"], thread["title"], Jsonb(path), expires))
    return {"token": token, "url": f"/shared/{token}", "expires_at": expires.isoformat() if expires else None}


@router.delete("/threads/{thread_id}/share", status_code=204)
async def revoke_shares(thread_id: str, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)) -> Response:
    try:
        tid = str(uuid.UUID(thread_id))
    except ValueError:
        raise ApiError(404, "not_found", "Thread not found") from None
    async with deps.pool.connection() as conn:
        if await thr.get_owned_thread(conn, user["id"], tid) is None:
            raise ApiError(404, "not_found", "Thread not found")
        await conn.execute(
            "UPDATE thread_shares SET revoked_at = now() WHERE thread_id = %s AND user_id = %s AND revoked_at IS NULL",
            (tid, user["id"]))
    return Response(status_code=204)


@router.get("/shared/{token}", dependencies=[Depends(rate_limit("shared", 60, per="ip"))])
async def read_shared(token: str, deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    """Public: no login. Revoked, expired and unknown links all answer the same 404."""
    if not (16 <= len(token) <= 64):
        raise ApiError(404, "not_found", "This link is not available")
    async with deps.pool.connection() as conn:
        cur = await conn.execute(
            """SELECT title, snapshot, created_at FROM thread_shares
                WHERE token = %s AND revoked_at IS NULL AND (expires_at IS NULL OR expires_at > now())""", (token,))
        row = await cur.fetchone()
    if row is None:
        raise ApiError(404, "not_found", "This link is not available")
    return {"title": row["title"], "messages": row["snapshot"], "shared_at": row["created_at"].isoformat()}
