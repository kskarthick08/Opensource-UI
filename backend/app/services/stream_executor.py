"""Internal bounded executor for persisted asynchronous model output."""

import asyncio
from collections.abc import AsyncIterator, Callable
from uuid import UUID

from app.db.session import pool
from app.services import stream_store
from app.services.async_stream_graph import stream_graph_async

POLL_SECONDS = 0.5
MAX_RUN_SECONDS = 120


def run_is_active(thread_id: UUID, run_id: UUID, user_id: UUID) -> bool:
    """Check ownership and status without retaining a connection."""
    with pool.connection() as conn:
        row = conn.execute(
            """SELECT 1 FROM chat_runs r
               JOIN chat_threads t ON t.id = r.thread_id
               WHERE r.thread_id = %s AND r.id = %s AND t.user_id = %s
                 AND r.status = 'running'""",
            (thread_id, run_id, user_id),
        ).fetchone()
    return row is not None


async def execute_stream(
    thread_id: UUID,
    run_id: UUID,
    user_id: UUID,
    messages: list[dict[str, str]],
    provider: Callable[[list[dict[str, str]]], AsyncIterator[str]],
) -> None:
    """Persist graph chunks in order, fencing cancellation and late results."""
    graph = stream_graph_async(messages, provider)
    next_chunk: asyncio.Task | None = None
    try:
        async with asyncio.timeout(MAX_RUN_SECONDS):
            while True:
                next_chunk = asyncio.create_task(anext(graph))
                while True:
                    done, _ = await asyncio.wait({next_chunk}, timeout=POLL_SECONDS)
                    if done:
                        break
                    if not await asyncio.to_thread(run_is_active, thread_id, run_id, user_id):
                        next_chunk.cancel()
                        await asyncio.gather(next_chunk, return_exceptions=True)
                        return
                try:
                    chunk = next_chunk.result()
                except StopAsyncIteration:
                    next_chunk = None
                    await asyncio.to_thread(stream_store.complete_stream, thread_id, run_id, user_id)
                    return
                next_chunk = None
                # SDK chunks may exceed the storage event limit.
                for start in range(0, len(chunk), stream_store.MAX_CHUNK_CHARS):
                    part = chunk[start : start + stream_store.MAX_CHUNK_CHARS]
                    if not await asyncio.to_thread(
                        stream_store.append_chunk, thread_id, run_id, user_id, part
                    ):
                        return
    except asyncio.CancelledError:
        await asyncio.shield(asyncio.to_thread(stream_store.fail_stream, thread_id, run_id, user_id))
        raise
    except Exception:
        await asyncio.to_thread(stream_store.fail_stream, thread_id, run_id, user_id)
    finally:
        if next_chunk is not None and not next_chunk.done():
            next_chunk.cancel()
            await asyncio.gather(next_chunk, return_exceptions=True)
        await graph.aclose()
