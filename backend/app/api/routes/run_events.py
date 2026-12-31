"""Authenticated SSE replay and polling for persisted run lifecycle events."""

import asyncio
import json
import time
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.api.dependencies import enforce_rate_limit, require_user
from app.db.session import pool

router = APIRouter(prefix="/api/chat/threads", tags=["run events"])
TERMINAL = {"completed", "failed", "cancelled"}
POLL_SECONDS = 1.0
HEARTBEAT_SECONDS = 15.0
MAX_STREAM_SECONDS = 110.0


def read_page(thread_id: UUID, run_id: UUID, user_id: UUID, after: int) -> tuple[str, list[dict]] | None:
    """Read the owned run and a bounded event page without retaining a connection."""
    with pool.connection() as conn:
        rows = conn.execute(
            """SELECT r.status, e.sequence, e.event_type, e.payload, e.created_at
               FROM chat_runs r
               JOIN chat_threads t ON t.id = r.thread_id
               LEFT JOIN LATERAL (
                   SELECT sequence, event_type, payload, created_at
                   FROM chat_run_events
                   WHERE thread_id = r.thread_id AND run_id = r.id AND sequence > %s
                   ORDER BY sequence LIMIT 100
               ) e ON TRUE
               WHERE r.thread_id = %s AND r.id = %s AND t.user_id = %s
               ORDER BY e.sequence""",
            (after, thread_id, run_id, user_id),
        ).fetchall()
        if not rows:
            return None
        events = [
            {key: row[key] for key in ("sequence", "event_type", "payload", "created_at")}
            for row in rows if row["sequence"] is not None
        ]
        return rows[0]["status"], events


def encode_event(event: dict) -> str:
    payload = {
        "v": 1,
        "sequence": event["sequence"],
        "type": event["event_type"],
        "payload": event["payload"],
        "created_at": event["created_at"].isoformat() if isinstance(event["created_at"], datetime) else event["created_at"],
    }
    return f"id: {event['sequence']}\nevent: run_event\ndata: {json.dumps(payload, ensure_ascii=True)}\n\n"


@router.get("/{thread_id}/runs/{run_id}/events/stream")
async def stream_run_events(
    thread_id: UUID,
    run_id: UUID,
    request: Request,
    after: int = Query(default=-1, ge=-1, le=9223372036854775807),
    user: dict = Depends(require_user),
):
    last_id = request.headers.get("last-event-id")
    if last_id is not None:
        try:
            after = int(last_id)
            if after < 0 or after > 9223372036854775807:
                raise ValueError
        except ValueError:
            raise HTTPException(400, "Invalid event ID.") from None

    await asyncio.to_thread(enforce_rate_limit, f"run-event-stream:{user['id']}", 30)
    initial = await asyncio.to_thread(read_page, thread_id, run_id, user["id"], after)
    if initial is None:
        raise HTTPException(404, "Run not found.")

    async def events():
        cursor = after
        started = time.monotonic()
        heartbeat = started
        page = initial
        while time.monotonic() - started < MAX_STREAM_SECONDS:
            try:
                current_user = await asyncio.to_thread(require_user, request)
            except HTTPException:
                yield 'event: error\ndata: {"code":"session_expired"}\n\n'
                return
            if current_user["id"] != user["id"] or current_user["session_id"] != user["session_id"]:
                yield 'event: error\ndata: {"code":"session_expired"}\n\n'
                return
            if page is None:
                yield 'event: error\ndata: {"code":"run_not_found"}\n\n'
                return
            state, rows = page
            for row in rows:
                cursor = row["sequence"]
                yield encode_event(row)
            if state in TERMINAL and len(rows) < 100:
                return
            now = time.monotonic()
            if now - heartbeat >= HEARTBEAT_SECONDS:
                yield ": heartbeat\n\n"
                heartbeat = now
            if len(rows) < 100:
                await asyncio.sleep(POLL_SECONDS)
            page = await asyncio.to_thread(read_page, thread_id, run_id, user["id"], cursor)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
