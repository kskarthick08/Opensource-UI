"""Usage API — token usage, cost tracking, session management, admin user management.

Mirrors NTT_Data_Hackathon_27/backend/app/api/usage.py adapted for MOA's psycopg3 pool.

Endpoints:
  GET /usage/me          — my token usage summary (daily/model breakdown)
  GET /usage/sessions    — my session history with per-session token counts
  GET /usage/threads     — per-thread token breakdown
  GET /admin/users       — admin: list all users with usage
  PUT /admin/users/{id}/role      — admin: change role
  PUT /admin/users/{id}/deactivate — admin: deactivate
  GET /admin/usage       — admin: platform-wide usage overview
"""
from __future__ import annotations

import logging
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.core.deps import current_user, Deps, get_deps

log = logging.getLogger("moa.usage")
router = APIRouter(tags=["usage"])

# ---------------------------------------------------------------------------
# Cost estimation (USD per 1 K tokens)
# ---------------------------------------------------------------------------
COST_PER_1K: dict[str, dict] = {
    "ollama":         {"prompt": 0.0,     "completion": 0.0},
    "vllm":           {"prompt": 0.0,     "completion": 0.0},
    "google_vertex":  {"prompt": 0.00025, "completion": 0.0005},
    "openai_gpt4":    {"prompt": 0.03,    "completion": 0.06},
    "openai_gpt35":   {"prompt": 0.001,   "completion": 0.002},
    "anthropic_opus": {"prompt": 0.015,   "completion": 0.075},
}


def estimate_cost(provider: str, prompt_tokens: int, completion_tokens: int) -> float:
    rates = COST_PER_1K.get(provider, {"prompt": 0.0, "completion": 0.0})
    return (prompt_tokens / 1000 * rates["prompt"]) + (completion_tokens / 1000 * rates["completion"])


# ---------------------------------------------------------------------------
# Internal helper (called by agents/runner)
# ---------------------------------------------------------------------------

async def log_token_usage(
    conn,
    *,
    user_id: str,
    thread_id: Optional[str],
    model_id: str,
    provider: str,
    prompt_tokens: int,
    completion_tokens: int,
    node_name: Optional[str] = None,
) -> None:
    """Write a token usage record. Silently fails to never disrupt agent flow."""
    try:
        total = prompt_tokens + completion_tokens
        cost = estimate_cost(provider, prompt_tokens, completion_tokens)
        await conn.execute(
            "INSERT INTO token_usage "
            "(user_id, thread_id, model_id, provider, prompt_tokens, completion_tokens, total_tokens, estimated_cost_usd, node_name) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (user_id, thread_id, model_id, provider, prompt_tokens, completion_tokens, total, cost, node_name),
        )
    except Exception:
        log.exception("token_usage_log_failed", extra={"user_id": user_id})


# ---------------------------------------------------------------------------
# GET /usage/me
# ---------------------------------------------------------------------------

@router.get("/usage/me")
async def my_usage(
    days: int = Query(30, ge=1, le=365),
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    """Return token usage summary for the current user."""
    uid = str(user.user_id)
    async with deps.pool.connection() as conn:
        summary_row = await (await conn.execute(
            """
            SELECT
              COUNT(*)                          AS call_count,
              COALESCE(SUM(prompt_tokens),0)    AS total_prompt,
              COALESCE(SUM(completion_tokens),0) AS total_completion,
              COALESCE(SUM(total_tokens),0)      AS total_tokens,
              COALESCE(SUM(estimated_cost_usd),0) AS total_cost,
              COUNT(DISTINCT thread_id)          AS thread_count
            FROM token_usage
            WHERE user_id = %s AND created_at >= now() - make_interval(days => %s)
            """,
            (uid, days),
        )).fetchone()

        by_model = await (await conn.execute(
            """
            SELECT model_id, provider,
              COALESCE(SUM(total_tokens),0)      AS tokens,
              COALESCE(SUM(estimated_cost_usd),0) AS cost,
              COUNT(*)                             AS calls
            FROM token_usage
            WHERE user_id = %s AND created_at >= now() - make_interval(days => %s)
            GROUP BY model_id, provider ORDER BY tokens DESC
            """,
            (uid, days),
        )).fetchall()

        daily = await (await conn.execute(
            """
            SELECT date_trunc('day', created_at)::date AS day,
              COALESCE(SUM(total_tokens),0)       AS tokens,
              COALESCE(SUM(estimated_cost_usd),0) AS cost
            FROM token_usage
            WHERE user_id = %s AND created_at >= now() - make_interval(days => %s)
            GROUP BY day ORDER BY day
            """,
            (uid, days),
        )).fetchall()

    return {
        "period_days": days,
        "summary": dict(summary_row) if summary_row else {},
        "by_model": [dict(r) for r in by_model],
        "daily": [dict(r) for r in daily],
    }


# ---------------------------------------------------------------------------
# GET /usage/sessions
# ---------------------------------------------------------------------------

@router.get("/usage/sessions")
async def my_sessions(
    limit: int = Query(20, ge=1, le=100),
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    uid = str(user.user_id)
    async with deps.pool.connection() as conn:
        rows = await (await conn.execute(
            """
            SELECT s.id, s.ip_address, s.user_agent,
              s.started_at, s.last_active_at, s.ended_at, s.is_active,
              COUNT(DISTINCT t.id) AS thread_count,
              COALESCE(SUM(tu.total_tokens),0)       AS tokens_used,
              COALESCE(SUM(tu.estimated_cost_usd),0) AS cost_usd
            FROM user_sessions s
            LEFT JOIN threads t ON t.user_id = s.user_id
              AND t.created_at BETWEEN s.started_at AND COALESCE(s.ended_at, now())
            LEFT JOIN token_usage tu ON tu.user_id = s.user_id
              AND tu.created_at BETWEEN s.started_at AND COALESCE(s.ended_at, now())
            WHERE s.user_id = %s
            GROUP BY s.id ORDER BY s.started_at DESC LIMIT %s
            """,
            (uid, limit),
        )).fetchall()
    return {"sessions": [dict(r) for r in rows]}


# ---------------------------------------------------------------------------
# GET /usage/threads
# ---------------------------------------------------------------------------

@router.get("/usage/threads")
async def thread_usage(
    limit: int = Query(20, ge=1, le=100),
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    uid = str(user.user_id)
    async with deps.pool.connection() as conn:
        rows = await (await conn.execute(
            """
            SELECT t.id AS thread_id, t.title, t.created_at,
              COUNT(tu.id)                         AS llm_calls,
              COALESCE(SUM(tu.total_tokens),0)      AS total_tokens,
              COALESCE(SUM(tu.estimated_cost_usd),0) AS cost_usd,
              string_agg(DISTINCT tu.model_id, ', ') AS models_used
            FROM threads t
            LEFT JOIN token_usage tu ON tu.thread_id = t.id
            WHERE t.user_id = %s
            GROUP BY t.id, t.title, t.created_at
            ORDER BY t.created_at DESC LIMIT %s
            """,
            (uid, limit),
        )).fetchall()
    return {"threads": [dict(r) for r in rows]}


# ---------------------------------------------------------------------------
# Admin helpers
# ---------------------------------------------------------------------------

async def _require_admin(user=Depends(current_user)) -> object:
    if getattr(user, "role", None) != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return user


@router.get("/admin/users")
async def admin_list_users(
    admin=Depends(_require_admin),
    deps: Deps = Depends(get_deps),
):
    async with deps.pool.connection() as conn:
        rows = await (await conn.execute(
            """
            SELECT u.id, u.email, u.display_name, u.role, u.is_active,
              u.created_at, u.last_login_at,
              COALESCE(SUM(tu.total_tokens),0)      AS total_tokens,
              COALESCE(SUM(tu.estimated_cost_usd),0) AS total_cost,
              COUNT(DISTINCT t.id)                   AS thread_count
            FROM users u
            LEFT JOIN token_usage tu ON tu.user_id = u.id
            LEFT JOIN threads t ON t.user_id = u.id
            GROUP BY u.id ORDER BY u.created_at DESC
            """
        )).fetchall()
    return {"users": [dict(r) for r in rows]}


class UpdateRoleRequest(BaseModel):
    role: str  # user | admin | viewer


@router.put("/admin/users/{user_id}/role")
async def admin_update_role(
    user_id: str,
    request: UpdateRoleRequest,
    admin=Depends(_require_admin),
    deps: Deps = Depends(get_deps),
):
    if request.role not in ("user", "admin", "viewer"):
        raise HTTPException(status_code=400, detail="Invalid role")
    async with deps.pool.connection() as conn:
        await conn.execute(
            "UPDATE users SET role = %s WHERE id = %s",
            (request.role, user_id),
        )
    return {"updated": user_id, "role": request.role}


@router.put("/admin/users/{user_id}/deactivate")
async def admin_deactivate_user(
    user_id: str,
    admin=Depends(_require_admin),
    deps: Deps = Depends(get_deps),
):
    async with deps.pool.connection() as conn:
        await conn.execute(
            "UPDATE users SET is_active = false WHERE id = %s", (user_id,)
        )
    return {"deactivated": user_id}


@router.get("/admin/usage")
async def admin_usage_overview(
    days: int = Query(30, ge=1, le=365),
    admin=Depends(_require_admin),
    deps: Deps = Depends(get_deps),
):
    async with deps.pool.connection() as conn:
        totals_row = await (await conn.execute(
            """
            SELECT COUNT(DISTINCT user_id) AS active_users,
              COALESCE(SUM(total_tokens),0)       AS total_tokens,
              COALESCE(SUM(estimated_cost_usd),0) AS total_cost,
              COUNT(*)                             AS total_calls,
              COUNT(DISTINCT model_id)             AS models_used
            FROM token_usage WHERE created_at >= now() - make_interval(days => %s)
            """,
            (days,),
        )).fetchone()

        top_users = await (await conn.execute(
            """
            SELECT u.email, u.display_name, u.role,
              COALESCE(SUM(tu.total_tokens),0)       AS tokens,
              COALESCE(SUM(tu.estimated_cost_usd),0) AS cost,
              COUNT(*)                                AS calls
            FROM token_usage tu
            JOIN users u ON u.id = tu.user_id
            WHERE tu.created_at >= now() - make_interval(days => %s)
            GROUP BY u.id, u.email, u.display_name, u.role
            ORDER BY tokens DESC LIMIT 10
            """,
            (days,),
        )).fetchall()

        by_model = await (await conn.execute(
            """
            SELECT model_id, provider,
              COALESCE(SUM(total_tokens),0)       AS tokens,
              COALESCE(SUM(estimated_cost_usd),0) AS cost,
              COUNT(*)                             AS calls,
              COUNT(DISTINCT user_id)              AS unique_users
            FROM token_usage WHERE created_at >= now() - make_interval(days => %s)
            GROUP BY model_id, provider ORDER BY tokens DESC
            """,
            (days,),
        )).fetchall()

    return {
        "period_days": days,
        "totals": dict(totals_row) if totals_row else {},
        "top_users": [dict(r) for r in top_users],
        "by_model": [dict(r) for r in by_model],
    }
