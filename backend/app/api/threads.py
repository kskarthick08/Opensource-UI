"""Thread and message REST endpoints (doc 05, 5.4 and 5.5). Every lookup is scoped to the caller."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Response

from app.api.schemas import MessagePatch, ThreadCreate, ThreadPatch
from app.core.deps import Deps, current_user, get_deps
from app.core.errors import ApiError
from app.db.repo import messages as msgs
from app.db.repo import threads as thr

router = APIRouter()


def _thread(row: dict[str, Any]) -> dict[str, Any]:
    return {k: row[k] for k in (
        "id", "title", "is_pinned", "is_temporary", "persona_id", "model", "active_leaf_id",
        "settings", "archived_at", "created_at", "updated_at") if k in row}


def _message(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    out["thinking_content"] = out.get("thinking_content")
    return out


@router.get("/threads")
async def list_threads(
    limit: int = Query(50, ge=1, le=100), cursor: str | None = None, q: str | None = None,
    pinned: bool | None = None, archived: bool = False,
    user: dict = Depends(current_user), deps: Deps = Depends(get_deps),
) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        rows, nxt = await thr.list_threads(conn, user["id"], limit=limit, cursor=cursor, q=q,
                                           pinned=pinned, archived=archived)
    return {"items": [_thread(r) for r in rows], "next_cursor": nxt}


@router.get("/threads/search")
async def search_threads(
    q: str = Query(min_length=1), user: dict = Depends(current_user), deps: Deps = Depends(get_deps),
) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        return {"items": await thr.search_messages(conn, user["id"], q)}


@router.post("/threads", status_code=201)
async def create_thread(
    body: ThreadCreate, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        row = await thr.create_thread(conn, user["id"], persona_id=body.persona_id, model=body.model,
                                      is_temporary=body.is_temporary, title=body.title)
    return _thread(row)


@router.get("/threads/{thread_id}")
async def get_thread(
    thread_id: str, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        row = await thr.get_owned_thread(conn, user["id"], thread_id)
        if row is None:
            raise ApiError(404, "not_found", "Thread not found")
        tree = await msgs.load_tree(conn, row["id"])
    return {"thread": _thread(row), "messages": [_message(m) for m in tree]}


@router.patch("/threads/{thread_id}")
async def patch_thread(
    thread_id: str, body: ThreadPatch, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    changes = body.model_dump(exclude_unset=True)
    archived = changes.pop("archived", None)
    async with deps.pool.connection() as conn:
        try:
            row = await thr.update_thread(conn, user["id"], thread_id, changes, archived=archived)
        except ValueError as exc:
            raise ApiError(422, "validation_error", str(exc)) from exc
    if row is None:
        raise ApiError(404, "not_found", "Thread not found")
    return _thread(row)


@router.delete("/threads/{thread_id}", status_code=204)
async def delete_thread(
    thread_id: str, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)
) -> Response:
    async with deps.pool.connection() as conn:
        if not await thr.soft_delete(conn, user["id"], thread_id):
            raise ApiError(404, "not_found", "Thread not found")
    for run in deps.runs.active():
        if run.thread_id == thread_id:
            run.cancel("thread_deleted")
    return Response(status_code=204)


@router.post("/threads/{thread_id}/restore")
async def restore_thread(
    thread_id: str, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        row = await thr.restore(conn, user["id"], thread_id)
    if row is None:
        raise ApiError(404, "not_found", "Thread not found")
    return _thread(row)


@router.patch("/messages/{message_id}")
async def patch_message(
    message_id: str, body: MessagePatch, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        if await msgs.get_owned_message(conn, message_id, user["id"]) is None:
            raise ApiError(404, "not_found", "Message not found")
        if body.feedback is not None:
            await msgs.set_feedback(conn, message_id, body.feedback, body.feedback_comment)
        row = await msgs.get_message(conn, message_id)
    return _message(row or {})


@router.delete("/messages/{message_id}", status_code=204)
async def delete_message(
    message_id: str, response: Response, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)
) -> Response:
    async with deps.pool.connection() as conn:
        if await msgs.get_owned_message(conn, message_id, user["id"]) is None:
            raise ApiError(404, "not_found", "Message not found")
        _, leaf = await msgs.delete_subtree(conn, message_id)
    return Response(status_code=204, headers={"X-Active-Leaf": str(leaf) if leaf else ""})
