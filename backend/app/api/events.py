"""Per-user out-of-band SSE channel (doc 05: `GET /events`).

Carries `document_status` (the ingestion worker is a separate process, so changes are picked up by polling the
caller's own documents: cheap, indexed by owner, only rows touched since the last tick) merged with `title`,
`memory_saved` and `thread_updated`, which workers publish on the shared Redis bus (`user:{id}:events`).
"""
from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.core.deps import Deps, current_user, get_deps
from app.services.bus import user_channel
from app.stream.run import sse

router = APIRouter()
POLL_S = 1.5
PING_S = 15.0
SSE_HEADERS = {"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"}


async def document_events(
    pool: Any, user_id: Any, *, poll_s: float = POLL_S, ping_s: float = PING_S, ticks: int | None = None
) -> AsyncIterator[str]:
    """Yield SSE frames. `ticks` bounds the number of polls (tests only); None runs until the client disconnects."""
    async with pool.connection() as conn:
        cur = await conn.execute("SELECT now() AS t")
        since = (await cur.fetchone())["t"]  # the database's clock, so app/db clock skew cannot lose updates
    seen: dict[str, tuple[Any, str, int]] = {}
    seq = 0
    last_sent = time.monotonic()
    done = 0
    while ticks is None or done < ticks:
        async with pool.connection() as conn:
            cur = await conn.execute(
                """SELECT id, collection_id, status, progress, error, chunk_count, updated_at FROM documents
                    WHERE owner_id = %s AND updated_at >= %s ORDER BY updated_at""", (user_id, since))
            rows = await cur.fetchall()
        for r in rows:
            key = str(r["id"])
            state = (r["updated_at"], r["status"], r["progress"])
            if seen.get(key) == state:
                continue
            seen[key] = state
            since = max(since, r["updated_at"])
            seq += 1
            yield sse(seq, "document_status", {
                "v": 1, "seq": seq, "id": key, "collection_id": str(r["collection_id"]), "status": r["status"],
                "progress": r["progress"], "error": r["error"], "chunk_count": r["chunk_count"]})
            last_sent = time.monotonic()
        if time.monotonic() - last_sent >= ping_s:
            yield ": ping\n\n"
            last_sent = time.monotonic()
        done += 1
        await asyncio.sleep(poll_s)


def bus_frame(raw: str) -> str | None:
    """SSE frame for one bus message `{"event": ..., ...}`. No `id:` line: this channel is never replayed."""
    try:
        data = json.loads(raw)
        kind = str(data.pop("event"))
    except (ValueError, KeyError, AttributeError, TypeError):
        return None
    return f"event: {kind}\ndata: {json.dumps({'v': 1, **data}, separators=(',', ':'), default=str)}\n\n"


async def merged_events(
    deps: Deps, user_id: Any, *, poll_s: float = POLL_S, ping_s: float = PING_S
) -> AsyncIterator[str]:
    """Document status (polled: the ingest worker is another process) merged with bus events (title, memory_saved,
    thread_updated). Any API replica can serve any user because the bus is shared."""
    queue: asyncio.Queue[str] = asyncio.Queue()

    async def pump_documents() -> None:
        async for frame in document_events(deps.pool, user_id, poll_s=poll_s, ping_s=ping_s):
            await queue.put(frame)

    async def pump_bus() -> None:
        async for raw in deps.bus.subscribe(user_channel(user_id)):
            frame = bus_frame(raw)
            if frame:
                await queue.put(frame)

    tasks = [asyncio.create_task(pump_documents()), asyncio.create_task(pump_bus())]
    try:
        while True:
            yield await queue.get()
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


@router.get("/events")
async def events(user: dict = Depends(current_user), deps: Deps = Depends(get_deps)) -> StreamingResponse:
    return StreamingResponse(merged_events(deps, user["id"]), media_type="text/event-stream", headers=SSE_HEADERS)
