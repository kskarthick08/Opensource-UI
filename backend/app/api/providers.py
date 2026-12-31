"""Providers API — model provider CRUD and system prompt versioning.

Mirrors NTT_Data_Hackathon_27/backend/app/api/providers.py with psycopg3 (plain SQL).

Endpoints:
  GET  /providers                  — list providers visible to the caller
  POST /providers                  — create a provider (admin or own)
  PUT  /providers/{id}             — update
  DELETE /providers/{id}           — delete
  GET  /providers/prompts          — list all system prompts
  POST /providers/prompts          — create/activate a new version for a role
  PUT  /providers/prompts/{id}     — patch content or is_active
"""
from __future__ import annotations

import json
import logging
import uuid
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.core.deps import current_user, Deps, get_deps

log = logging.getLogger("moa.providers")
router = APIRouter(prefix="/providers", tags=["providers"])


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------

class ProviderCreate(BaseModel):
    provider: str           # ollama | vllm | tgi | google_vertex | custom_openai_compatible
    model_name: str
    base_url: Optional[str] = None
    auth_mode: str = "none"
    credential_ref: Optional[str] = None
    params: Optional[dict] = None
    role: str = "default"


class ProviderUpdate(BaseModel):
    model_name: Optional[str] = None
    base_url: Optional[str] = None
    auth_mode: Optional[str] = None
    params: Optional[dict] = None
    role: Optional[str] = None
    is_active: Optional[bool] = None


class PromptCreate(BaseModel):
    role: str
    content: str


class PromptUpdate(BaseModel):
    content: Optional[str] = None
    is_active: Optional[bool] = None


# ---------------------------------------------------------------------------
# Model providers
# ---------------------------------------------------------------------------

@router.get("")
async def list_providers(
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    """Return providers visible to the caller (own + global)."""
    async with deps.pool.connection() as conn:
        rows = await conn.execute(
            "SELECT id, provider, model_name, base_url, auth_mode, params, role, is_active "
            "FROM model_providers WHERE user_id = %s OR user_id IS NULL ORDER BY role",
            (str(user.user_id),),
        )
        return {"providers": [dict(r) for r in await rows.fetchall()]}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_provider(
    request: ProviderCreate,
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    provider_id = str(uuid.uuid4())
    async with deps.pool.connection() as conn:
        await conn.execute(
            "INSERT INTO model_providers "
            "(id, user_id, provider, model_name, base_url, auth_mode, credential_ref, params, role) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s)",
            (
                provider_id, str(user.user_id), request.provider, request.model_name,
                request.base_url, request.auth_mode, request.credential_ref,
                json.dumps(request.params or {}), request.role,
            ),
        )
    return {"id": provider_id, "provider": request.provider, "role": request.role}


@router.put("/{provider_id}")
async def update_provider(
    provider_id: str,
    request: ProviderUpdate,
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    updates: dict[str, Any] = {}
    if request.model_name is not None:
        updates["model_name"] = request.model_name
    if request.base_url is not None:
        updates["base_url"] = request.base_url
    if request.auth_mode is not None:
        updates["auth_mode"] = request.auth_mode
    if request.params is not None:
        updates["params"] = json.dumps(request.params)
    if request.role is not None:
        updates["role"] = request.role
    if request.is_active is not None:
        updates["is_active"] = request.is_active

    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    set_parts = []
    values = []
    for k, v in updates.items():
        if k == "params":
            set_parts.append(f"{k} = %s::jsonb")
        else:
            set_parts.append(f"{k} = %s")
        values.append(v)
    values.extend([provider_id, str(user.user_id)])

    async with deps.pool.connection() as conn:
        result = await conn.execute(
            f"UPDATE model_providers SET {', '.join(set_parts)}, updated_at = now() "
            "WHERE id = %s AND user_id = %s",
            values,
        )
        if result.rowcount == 0:
            raise HTTPException(status_code=404, detail="Provider not found or not owned by you")
    return {"updated": provider_id}


@router.delete("/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_provider(
    provider_id: str,
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    async with deps.pool.connection() as conn:
        await conn.execute(
            "DELETE FROM model_providers WHERE id = %s AND user_id = %s",
            (provider_id, str(user.user_id)),
        )


# ---------------------------------------------------------------------------
# System prompts
# ---------------------------------------------------------------------------

@router.get("/prompts")
async def list_prompts(deps: Deps = Depends(get_deps)):
    """Return all system prompts (all versions)."""
    async with deps.pool.connection() as conn:
        rows = await conn.execute(
            "SELECT id, role, version, is_active, created_at FROM system_prompts ORDER BY role, version DESC"
        )
        return {"prompts": [dict(r) for r in await rows.fetchall()]}


@router.get("/prompts/{role}/active")
async def get_active_prompt(role: str, deps: Deps = Depends(get_deps)):
    """Return the active prompt content for a role (used by the agent graph)."""
    async with deps.pool.connection() as conn:
        row = await (await conn.execute(
            "SELECT id, role, version, content FROM system_prompts WHERE role = %s AND is_active = true LIMIT 1",
            (role,),
        )).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"No active prompt for role '{role}'")
    return dict(row)


@router.post("/prompts", status_code=status.HTTP_201_CREATED)
async def create_prompt(
    request: PromptCreate,
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    """Create a new prompt version for a role, deactivating the previous active one."""
    async with deps.pool.connection() as conn:
        # Deactivate existing active version for this role
        await conn.execute(
            "UPDATE system_prompts SET is_active = false WHERE role = %s AND is_active = true",
            (request.role,),
        )
        # Insert new version (auto-increment version number)
        row = await (await conn.execute(
            "INSERT INTO system_prompts (role, version, content, is_active, created_by) "
            "SELECT %s, COALESCE(MAX(version)+1, 1), %s, true, %s "
            "FROM system_prompts WHERE role = %s "
            "RETURNING id, version",
            (request.role, request.content, str(user.user_id), request.role),
        )).fetchone()
    return {"id": str(row["id"]) if row else None, "role": request.role}


@router.put("/prompts/{prompt_id}")
async def update_prompt(
    prompt_id: str,
    request: PromptUpdate,
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    updates: dict = {}
    if request.content is not None:
        updates["content"] = request.content
    if request.is_active is not None:
        updates["is_active"] = request.is_active
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    set_parts = [f"{k} = %s" for k in updates]
    values = list(updates.values()) + [prompt_id]

    async with deps.pool.connection() as conn:
        result = await conn.execute(
            f"UPDATE system_prompts SET {', '.join(set_parts)} WHERE id = %s",
            values,
        )
        if result.rowcount == 0:
            raise HTTPException(status_code=404, detail="Prompt not found")
    return {"updated": prompt_id}


# ---------------------------------------------------------------------------
# Helper: resolve the active prompt for a role (used internally by agents)
# ---------------------------------------------------------------------------

async def get_system_prompt(conn, role: str, variables: dict | None = None) -> str:
    """
    Read the active system prompt for a role and substitute {variables}.
    Falls back to a default string if no prompt is seeded yet.
    """
    row = await (await conn.execute(
        "SELECT content FROM system_prompts WHERE role = %s AND is_active = true LIMIT 1",
        (role,),
    )).fetchone()
    if not row:
        return f"You are a {role} agent."
    content: str = row["content"]
    if variables:
        for k, v in variables.items():
            content = content.replace(f"{{{k}}}", str(v))
    return content
