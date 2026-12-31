"""Traces API — Langfuse trace links + HITL approval audit per thread.

Mirrors NTT_Data_Hackathon_27/backend/app/api/traces.py with psycopg3 (plain SQL).

Endpoints:
  GET /traces/{thread_id}  — return agent runs with Langfuse deep-links and HITL approvals
  POST /traces/record      — internal helper: record_approval_decision() called on resume
"""
from __future__ import annotations

import logging
import uuid
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.core.config import get_settings
from app.core.deps import current_user, Deps, get_deps

log = logging.getLogger("moa.traces")
router = APIRouter(prefix="/traces", tags=["traces"])


# ---------------------------------------------------------------------------
# GET /traces/{thread_id}
# ---------------------------------------------------------------------------

@router.get("/{thread_id}")
async def get_traces(
    thread_id: str,
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    """
    Return Langfuse trace links and HITL approval audit for a thread.
    Only the thread owner may read traces.
    """
    settings = get_settings()
    uid = str(user.user_id)

    async with deps.pool.connection() as conn:
        # Verify ownership
        owner = await (await conn.execute(
            "SELECT 1 FROM threads WHERE id = %s AND user_id = %s",
            (thread_id, uid),
        )).fetchone()
        if not owner:
            raise HTTPException(status_code=404, detail="Thread not found")

        # Agent runs
        run_rows = await (await conn.execute(
            "SELECT id, langfuse_trace_id, langfuse_project, started_at, finished_at, status "
            "FROM agent_runs WHERE thread_id = %s ORDER BY started_at",
            (thread_id,),
        )).fetchall()

        runs = []
        for row in run_rows:
            r = dict(row)
            r["id"] = str(r["id"])
            # Build Langfuse deep-link if configured
            if r.get("langfuse_trace_id") and settings.langfuse_enabled and not settings.langfuse_public_key.startswith("pk-lf-placeholder"):
                r["langfuse_url"] = f"{settings.langfuse_host}/traces/{r['langfuse_trace_id']}"
            else:
                r["langfuse_url"] = None
            runs.append(r)

        # HITL approvals
        approval_rows = await (await conn.execute(
            "SELECT id, checkpoint_id, node_name, decision, request_payload, "
            "decision_payload, langfuse_trace_id, created_at, decided_at "
            "FROM hitl_approvals WHERE thread_id = %s ORDER BY created_at",
            (thread_id,),
        )).fetchall()
        approvals = [dict(r) for r in approval_rows]

    return {
        "thread_id": thread_id,
        "runs": runs,
        "hitl_approvals": approvals,
        "langfuse_host": settings.langfuse_host,
        "langfuse_enabled": settings.langfuse_enabled,
    }


# ---------------------------------------------------------------------------
# Internal helper: record an agent run (called at stream start)
# ---------------------------------------------------------------------------

async def create_agent_run(
    conn,
    *,
    thread_id: Optional[str],
    user_id: Optional[str],
    run_id: Optional[str] = None,
) -> str:
    """Insert an agent_runs row and return the run id."""
    rid = run_id or str(uuid.uuid4())
    try:
        await conn.execute(
            "INSERT INTO agent_runs (id, thread_id, user_id, status) VALUES (%s, %s, %s, 'running')",
            (rid, thread_id, user_id),
        )
    except Exception:
        log.exception("create_agent_run_failed")
    return rid


async def complete_agent_run(conn, run_id: str, *, status: str = "completed", langfuse_trace_id: Optional[str] = None) -> None:
    """Mark an agent run complete/failed/interrupted."""
    try:
        await conn.execute(
            "UPDATE agent_runs SET status = %s, finished_at = now(), langfuse_trace_id = COALESCE(%s, langfuse_trace_id) WHERE id = %s",
            (status, langfuse_trace_id, run_id),
        )
    except Exception:
        log.exception("complete_agent_run_failed")


# ---------------------------------------------------------------------------
# Internal helper: record HITL approval decision (called on POST .../resume)
# ---------------------------------------------------------------------------

async def record_approval_decision(
    conn,
    *,
    thread_id: Optional[str],
    message_id: Optional[str],
    node_name: Optional[str],
    decision: str,
    request_payload: Optional[dict] = None,
    decision_payload: Optional[dict] = None,
    decided_by: Optional[str] = None,
    approval_id: Optional[str] = None,
) -> str:
    """
    Upsert a hitl_approvals row.
    Returns the approval id.
    """
    import json
    aid = approval_id or str(uuid.uuid4())
    try:
        await conn.execute(
            "INSERT INTO hitl_approvals "
            "(id, thread_id, message_id, node_name, decision, request_payload, decision_payload, decided_by, decided_at) "
            "VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, now()) "
            "ON CONFLICT (id) DO UPDATE SET "
            "decision = EXCLUDED.decision, decision_payload = EXCLUDED.decision_payload, "
            "decided_by = EXCLUDED.decided_by, decided_at = now()",
            (
                aid, thread_id, message_id, node_name, decision,
                json.dumps(request_payload or {}),
                json.dumps(decision_payload or {}),
                decided_by,
            ),
        )
    except Exception:
        log.exception("record_approval_decision_failed")
    return aid


# ---------------------------------------------------------------------------
# Langfuse callback helper (called by run_graph)
# ---------------------------------------------------------------------------

def build_langfuse_handler(settings, *, session_id: str, user_id: str, trace_name: str) -> Optional[Any]:
    """
    Build a Langfuse callback handler if Langfuse is configured.
    Returns None if not configured — callers must handle None gracefully.
    """
    if not settings.langfuse_enabled:
        return None
    if settings.langfuse_public_key.startswith("pk-lf-placeholder"):
        return None
    try:
        from langfuse.callback import CallbackHandler
        return CallbackHandler(
            public_key=settings.langfuse_public_key,
            secret_key=settings.langfuse_secret_key,
            host=settings.langfuse_host,
            session_id=session_id,
            user_id=user_id,
            trace_name=trace_name,
        )
    except Exception as exc:
        log.warning("langfuse_handler_failed", extra={"error": str(exc)[:200]})
        return None
