"""Persona endpoints (doc 05, 5.7)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Response

from app.api.schemas import PersonaIn, PersonaPatch
from app.core.deps import Deps, current_user, get_deps
from app.core.errors import ApiError
from app.db.repo import models as models_repo
from app.db.repo import personas as repo

router = APIRouter(prefix="/personas")


async def _check_model(conn: Any, user: dict[str, Any], alias: str | None) -> None:
    if not alias:
        return
    if await models_repo.resolve(conn, user, alias) is None:
        raise ApiError(422, "validation_error", "default_model is not an available model")


@router.get("")
async def list_personas(
    scope: str = Query("all", pattern="^(mine|shared|all)$"),
    user: dict = Depends(current_user), deps: Deps = Depends(get_deps),
) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        rows = await repo.list_visible(conn, user["id"], scope)
    return {"items": [repo.present(r, user["id"]) for r in rows]}


@router.post("", status_code=201)
async def create_persona(
    body: PersonaIn, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        await _check_model(conn, user, body.default_model)
        row = await repo.create(conn, user["id"], body.model_dump())
    return repo.present(row, user["id"])


@router.get("/{persona_id}")
async def get_persona(
    persona_id: str, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        row = await repo.get_visible(conn, user["id"], persona_id)
    if row is None:
        raise ApiError(404, "not_found", "Persona not found")
    return repo.present(row, user["id"])


@router.patch("/{persona_id}")
async def patch_persona(
    persona_id: str, body: PersonaPatch, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    changes = body.model_dump(exclude_unset=True)
    async with deps.pool.connection() as conn:
        await _check_model(conn, user, changes.get("default_model"))
        row = await repo.update(conn, user["id"], persona_id, changes, is_admin=user["role"] == "admin")
    if row is None:
        raise ApiError(404, "not_found", "Persona not found")
    return repo.present(row, user["id"])


@router.delete("/{persona_id}", status_code=204)
async def delete_persona(
    persona_id: str, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)
) -> Response:
    async with deps.pool.connection() as conn:
        if not await repo.delete(conn, user["id"], persona_id, is_admin=user["role"] == "admin"):
            raise ApiError(404, "not_found", "Persona not found")
    return Response(status_code=204)


@router.post("/{persona_id}/duplicate", status_code=201)
async def duplicate_persona(
    persona_id: str, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        row = await repo.duplicate(conn, user["id"], persona_id)
    if row is None:
        raise ApiError(404, "not_found", "Persona not found")
    return repo.present(row, user["id"])
