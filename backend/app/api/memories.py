"""Long-term memory endpoints (doc 05, 5.9)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Response

from app.api.schemas import MemoryIn, MemoryPatch, MemorySettingsIn
from app.core.deps import Deps, current_user, get_deps
from app.core.errors import ApiError
from app.db.repo import memories as repo
from app.db.repo import users as users_repo

router = APIRouter(prefix="/memories")


def memory_enabled(user: dict[str, Any]) -> bool:
    return bool((user.get("settings") or {}).get("memory_enabled", True))


@router.get("")
async def list_memories(
    category: str | None = None, q: str | None = None, limit: int = Query(100, ge=1, le=500),
    user: dict = Depends(current_user), deps: Deps = Depends(get_deps),
) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        rows = await repo.list_for_user(conn, user["id"], category=category, q=q, limit=limit)
    return {"items": rows, "next_cursor": None}


@router.post("", status_code=201)
async def create_memory(
    body: MemoryIn, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        row = await repo.add(conn, user["id"], body.content, body.category)
    if row is None:
        raise ApiError(409, "conflict", "That memory already exists")
    return row


@router.get("/settings")
async def get_settings(user: dict = Depends(current_user)) -> dict[str, Any]:
    return {"enabled": memory_enabled(user)}


@router.put("/settings")
async def put_settings(
    body: MemorySettingsIn, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        await users_repo.update_profile(conn, user["id"], settings={"memory_enabled": body.enabled})
    return {"enabled": body.enabled}


@router.patch("/{memory_id}")
async def patch_memory(
    memory_id: str, body: MemoryPatch, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        row = await repo.update(conn, user["id"], memory_id, body.model_dump(exclude_unset=True))
    if row is None:
        raise ApiError(404, "not_found", "Memory not found")
    return row


@router.delete("/{memory_id}", status_code=204)
async def delete_memory(
    memory_id: str, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)
) -> Response:
    async with deps.pool.connection() as conn:
        if not await repo.delete(conn, user["id"], memory_id):
            raise ApiError(404, "not_found", "Memory not found")
    return Response(status_code=204)


@router.delete("", status_code=204)
async def delete_all_memories(
    x_confirm: str | None = Header(default=None),
    user: dict = Depends(current_user), deps: Deps = Depends(get_deps),
) -> Response:
    if x_confirm != "delete-all":
        raise ApiError(422, "validation_error", "Send header X-Confirm: delete-all")
    async with deps.pool.connection() as conn:
        await repo.delete_all(conn, user["id"])
    return Response(status_code=204)
