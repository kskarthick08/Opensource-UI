"""Model list for the header switcher (doc 05, 5.3). Filtered by the caller's permissions."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from app.core.deps import Deps, current_user, get_deps
from app.db.repo import models as models_repo

router = APIRouter()


@router.get("/models")
async def list_models(user: dict = Depends(current_user), deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        return {"items": await models_repo.list_visible(conn, user)}
