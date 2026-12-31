"""Skills API — reusable prompt+tool recipe CRUD.

Mirrors NTT_Data_Hackathon_27/backend/app/api/skills.py with improvements:
- JSON body validation via Pydantic
- created_by tracking
- usage_count increment helper
"""
from __future__ import annotations

import logging
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.core.deps import Deps, get_deps
from app.core.deps import current_user

log = logging.getLogger("moa.skills")
router = APIRouter(prefix="/skills", tags=["skills"])


class SkillCreate(BaseModel):
    name: str
    description: Optional[str] = None
    trigger_pattern: Optional[str] = None
    prompt_template: Optional[str] = None
    tool_names: Optional[list[str]] = None


class SkillUpdate(BaseModel):
    description: Optional[str] = None
    trigger_pattern: Optional[str] = None
    prompt_template: Optional[str] = None
    tool_names: Optional[list[str]] = None


@router.get("")
async def list_skills(deps: Deps = Depends(get_deps)):
    """Return all skills ordered by usage count descending."""
    async with deps.pool.connection() as conn:
        rows = await conn.execute(
            "SELECT id, name, description, trigger_pattern, tool_names, usage_count, created_at "
            "FROM skills ORDER BY usage_count DESC",
        )
        return {"skills": [dict(r) for r in await rows.fetchall()]}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_skill(
    request: SkillCreate,
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    """Create a new skill. Authenticated users only."""
    import json
    skill_id = str(uuid.uuid4())
    async with deps.pool.connection() as conn:
        await conn.execute(
            "INSERT INTO skills (id, name, description, trigger_pattern, prompt_template, tool_names, created_by) "
            "VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s)",
            (
                skill_id, request.name, request.description,
                request.trigger_pattern, request.prompt_template,
                json.dumps(request.tool_names or []), str(user.user_id),
            ),
        )
    return {"id": skill_id, "name": request.name}


@router.get("/{skill_id}")
async def get_skill(skill_id: str, deps: Deps = Depends(get_deps)):
    """Return a single skill by ID."""
    async with deps.pool.connection() as conn:
        row = await (await conn.execute(
            "SELECT * FROM skills WHERE id = %s", (skill_id,)
        )).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Skill not found")
    return dict(row)


@router.put("/{skill_id}")
async def update_skill(
    skill_id: str,
    request: SkillUpdate,
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    """Update a skill. Authenticated users only."""
    import json
    updates: dict = {}
    if request.description is not None:
        updates["description"] = request.description
    if request.trigger_pattern is not None:
        updates["trigger_pattern"] = request.trigger_pattern
    if request.prompt_template is not None:
        updates["prompt_template"] = request.prompt_template
    if request.tool_names is not None:
        updates["tool_names"] = json.dumps(request.tool_names)

    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    updates["updated_at"] = "now()"
    set_parts = []
    values = []
    for k, v in updates.items():
        if k == "updated_at":
            set_parts.append(f"{k} = now()")
        elif k == "tool_names":
            set_parts.append(f"{k} = %s::jsonb")
            values.append(v)
        else:
            set_parts.append(f"{k} = %s")
            values.append(v)
    values.append(skill_id)

    async with deps.pool.connection() as conn:
        result = await conn.execute(
            f"UPDATE skills SET {', '.join(set_parts)} WHERE id = %s",
            values,
        )
        if result.rowcount == 0:
            raise HTTPException(status_code=404, detail="Skill not found")
    return {"updated": skill_id}


@router.delete("/{skill_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_skill(
    skill_id: str,
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    """Delete a skill. Authenticated users only."""
    async with deps.pool.connection() as conn:
        await conn.execute("DELETE FROM skills WHERE id = %s", (skill_id,))


async def bump_usage(conn, skill_id: str) -> None:
    """Increment skill usage_count. Called by the planner when a skill is applied."""
    await conn.execute(
        "UPDATE skills SET usage_count = usage_count + 1 WHERE id = %s", (skill_id,)
    )
