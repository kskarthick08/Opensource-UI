"""Streaming endpoints (doc 03, 3.10 and 3.11; doc 05, 5.5): send/edit/regenerate, cancel and reattach."""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.knowledge import get_store
from app.api.schemas import SendMessageIn
from app.services.attachments import attach_media, check_vision
from app.core.deps import Deps, current_user, get_deps, rate_limit
from app.core.errors import ApiError
from app.api.memories import memory_enabled
from app.db.repo import memories as memories_repo
from app.db.repo import messages as msgs
from app.db.repo import models as models_repo
from app.db.repo import personas as personas_repo
from app.services.bus import CANCEL_CHANNEL
from app.stream.outbox import PING
from app.stream.run import Run, sse
from app.stream.runner import resume_graph, run_graph
from app.stream.turns import create_turn

router = APIRouter()
RECONNECT_GRACE_S = 20
SSE_HEADERS = {"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"}


async def resolve_model(conn: Any, user: dict[str, Any], alias: str | None) -> str | None:
    """Alias -> upstream model name, checked against what this user may see. Never trust the client's string."""
    row = await models_repo.resolve(conn, user, alias)
    if row is None:
        if alias:
            raise ApiError(403, "model_not_allowed", "That model is not available")
        return None
    return row["upstream_name"]


def _node(row: dict[str, Any]) -> dict[str, Any]:
    return {"id": str(row["id"]), "parent_id": str(row["parent_id"]) if row["parent_id"] else None,
            "sibling_index": row["sibling_index"]}


async def _frames(run: Run, after: int) -> AsyncIterator[str]:
    run.attach()
    try:
        async for item in run.subscribe(after=after):
            if item is PING:
                yield ": ping\n\n"
                continue
            seq, kind, payload = item
            yield sse(seq, kind, payload)
    except asyncio.CancelledError:  # the HTTP connection went away: Stop is an explicit cancel call
        run.on_client_gone(RECONNECT_GRACE_S)
        raise
    finally:
        run.detach()


async def _reattach_response(deps: Deps, user: dict[str, Any], message_id: str, last_event_id: int) -> StreamingResponse:
    async with deps.pool.connection() as conn:
        row = await msgs.get_owned_message(conn, message_id, user["id"])
    if row is None:
        raise ApiError(404, "not_found", "Message not found")

    run = deps.runs.get(message_id)
    if run is not None:
        return StreamingResponse(_frames(run, last_event_id), media_type="text/event-stream", headers=SSE_HEADERS)

    buffered = await deps.bus.read_events(message_id, last_event_id)  # another replica may have run it

    async def finished() -> AsyncIterator[str]:
        seq = last_event_id
        for s, kind, payload in buffered:
            seq = s
            yield sse(s, kind, payload)
        if buffered and buffered[-1][1] in ("done", "error"):
            return
        seq += 1
        base = {"v": 1, "seq": seq, "message_id": message_id}
        if row["status"] == "complete":
            yield sse(seq, "done", {**base, "finish_reason": row["finish_reason"] or "stop",
                                    "usage": row["usage"] or {}, "active_leaf_id": message_id})
        else:
            yield sse(seq, "error", {**base, "code": "interrupted" if row["status"] == "streaming" else "failed",
                                     "message": "The response was interrupted.", "retryable": True})

    return StreamingResponse(finished(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.post("/threads/{thread_id}/messages/stream")
async def stream_message(
    thread_id: str, body: SendMessageIn, user: dict = Depends(current_user), deps: Deps = Depends(get_deps),
    _rl: None = Depends(rate_limit("stream", 30)),
    idempotency_key: str | None = Header(None),
) -> StreamingResponse:
    idem = f"{user['id']}:{idempotency_key[:100]}" if idempotency_key else None
    if idem:
        if not await deps.bus.idem_set(idem, "pending"):
            prior = await deps.bus.idem_get(idem)
            if prior and prior != "pending":  # a repeat gets the original stream back, not a duplicate message
                return await _reattach_response(deps, user, prior, 0)
            raise ApiError(409, "conflict", "A request with this Idempotency-Key is already in progress")
    try:
        return await _start_stream(thread_id, body, user, deps, idem)
    except BaseException:
        if idem:
            await deps.bus.idem_del(idem)  # nothing was created: let the client retry with the same key
        raise


async def _start_stream(
    thread_id: str, body: SendMessageIn, user: dict[str, Any], deps: Deps, idem: str | None
) -> StreamingResponse:
    async with deps.pool.connection() as conn:
        persona = None
        if body.persona_id:
            persona = await personas_repo.get_visible(conn, user["id"], body.persona_id)
            if persona is None:
                raise ApiError(404, "not_found", "Persona not found")
        alias = body.model or (persona["default_model"] if persona else None)
        model_row = await models_repo.resolve(conn, user, alias)
        if model_row is None and alias:
            raise ApiError(403, "model_not_allowed", "That model is not available")
        upstream = model_row["upstream_name"] if model_row else None
        async with conn.transaction():  # user and assistant rows commit before streaming starts
            thread, user_msg, user_node, asst, history = await create_turn(conn, user, thread_id, body)
            # Raising here rolls the whole turn back, including the attachment claim.
            check_vision(user_node.get("attachments") or [], model_row)
        await attach_media(history, get_store(deps), vision=bool(model_row and model_row.get("supports_vision")))
        if persona is None and thread.get("persona_id"):
            persona = await personas_repo.get_visible(conn, user["id"], thread["persona_id"])
        # Temporary chats and opted-out users never read memories.
        recalled: list[str] = []
        if not thread["is_temporary"] and memory_enabled(user):
            recalled = await memories_repo.recall(conn, user["id"])

    uid = str(user["id"])
    run = deps.runs.start(
        str(asst["id"]), uid,
        lambda r: run_graph(deps, history, thread, user, upstream, body, r, persona=persona, memories=recalled),
        thread_id=str(thread["id"]),
    )
    if idem:
        await deps.bus.idem_put(idem, str(asst["id"]))
    # The pump only runs at the next await, so this is still guaranteed to be event 1.
    run.out.put("message_created", {
        "user_message": _node(user_msg or user_node),
        "assistant_message": _node(asst),
        "thread": {"id": str(thread["id"]), "title": thread["title"]},
    })
    return StreamingResponse(_frames(run, 0), media_type="text/event-stream", headers=SSE_HEADERS)


@router.post("/messages/{message_id}/cancel", status_code=202)
async def cancel(
    message_id: str, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)
) -> dict[str, str]:
    async with deps.pool.connection() as conn:
        if await msgs.get_owned_message(conn, message_id, user["id"]) is None:
            raise ApiError(404, "not_found", "Message not found")
    run = deps.runs.get(message_id)
    if run is not None and run.user_id == str(user["id"]):
        run.cancel("user")  # idempotent
    else:  # the run may live on another replica: every replica listens on this channel
        await deps.bus.publish(CANCEL_CHANNEL, message_id)
    return {"status": "cancelling"}


class ResumeIn(BaseModel):
    value: str = Field(max_length=2000)


@router.post("/messages/{message_id}/resume")
async def resume(
    message_id: str, body: ResumeIn, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)
) -> StreamingResponse:
    """Answer an `interrupt` (tool approval / 4D discernment HITL) and stream the rest of the run."""
    live = deps.runs.get(message_id)
    if live is not None and not live.finished:
        raise ApiError(409, "conflict", "This message is still running")
    async with deps.pool.connection() as conn:
        row = await msgs.get_owned_message(conn, message_id, user["id"])
        if row is None:
            raise ApiError(404, "not_found", "Message not found")
        if not await msgs.mark_resuming(conn, message_id):  # atomic claim: a double click loses here
            raise ApiError(409, "conflict", "This message is not waiting for an answer")

        # ── Record HITL approval decision (phase 5 — NTT parity) ────────────
        try:
            from app.api.traces import record_approval_decision
            await record_approval_decision(
                conn,
                thread_id=str(row["thread_id"]),
                message_id=message_id,
                node_name=None,          # the interrupt node name is not stored separately
                decision=str(body.value)[:20] if isinstance(body.value, str) else "approved",
                decision_payload={"value": body.value} if not isinstance(body.value, str) else None,
                decided_by=str(user["id"]),
            )
        except Exception:
            pass  # never block the resume on audit write failures

    uid = str(user["id"])
    run = deps.runs.start(
        message_id, uid,
        lambda r: resume_graph(deps, r, row, uid, str(row["thread_id"]), body.value),
        thread_id=str(row["thread_id"]),
    )
    return StreamingResponse(_frames(run, 0), media_type="text/event-stream", headers=SSE_HEADERS)


@router.get("/messages/{message_id}/stream")
async def reattach(
    message_id: str, last_event_id: int = Query(0, ge=0),
    user: dict = Depends(current_user), deps: Deps = Depends(get_deps),
) -> StreamingResponse:
    return await _reattach_response(deps, user, message_id, last_event_id)
