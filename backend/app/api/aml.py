"""AML Investigator Copilot — dedicated API endpoints.

Mirrors NTT_Data_Hackathon_27/backend/app/api/aml.py adapted for MOA's
psycopg3 pool and existing auth/security patterns.

Endpoints:
  POST /aml/investigate        — start AML investigation (SSE stream)
  POST /aml/decision           — submit APPROVE / DECLINE / HOLD
  GET  /aml/audit/{alert_id}   — audit trail for an alert
  GET  /aml/draft/{alert_id}   — latest draft(s) for an alert
  POST /aml/chat               — unified: alert_id → pipeline, else → LLM chat
"""
from __future__ import annotations

import logging
import re
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from langchain_core.messages import HumanMessage
from langgraph.types import Command
from pydantic import BaseModel

from app.core.deps import current_user, Deps, get_deps

log = logging.getLogger("moa.api.aml")
router = APIRouter(prefix="/aml", tags=["aml"])

_ALERT_ID_PAT = re.compile(r'^[A-Za-z0-9_\-]{1,64}$')
_ALERT_IN_MSG = re.compile(r'\b(ALERT[-_]?[A-Za-z0-9]+)\b', re.IGNORECASE)


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------

class AMLInvestigateRequest(BaseModel):
    alert_id: str
    thread_id: Optional[str] = None


class AMLDecisionRequest(BaseModel):
    thread_id: str
    alert_id: str
    decision: str           # APPROVE | DECLINE | HOLD
    decision_status: str    # e.g. "Approved - Escalate"
    rationale: str
    corrected_draft: Optional[dict] = None


class AMLChatRequest(BaseModel):
    message: str
    thread_id: Optional[str] = None


# ---------------------------------------------------------------------------
# POST /aml/investigate
# ---------------------------------------------------------------------------

@router.post("/investigate")
async def aml_investigate(
    request: AMLInvestigateRequest,
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    """Start an AML investigation and stream pipeline progress as AG-UI SSE events."""
    alert_id = request.alert_id.strip().upper()
    if not _ALERT_ID_PAT.match(alert_id):
        raise HTTPException(status_code=400, detail="Invalid alert_id format.")

    user_id = str(user.user_id)
    thread_id = request.thread_id or str(uuid.uuid4())
    run_id = str(uuid.uuid4())

    aml_input = {
        "alert_id": alert_id, "investigator_id": user_id,
        "thread_id": thread_id,
        "messages": [HumanMessage(content=f"Investigate AML alert: {alert_id}")],
        "investigation_plan": None, "evidence": None, "timeline": None,
        "analytics": None, "findings": None, "draft": None, "validation": None,
        "validation_retry_count": 0, "hitl_decision": None,
        "pipeline_status": "running", "aml_ui_blocks": [], "audit_trail": None,
    }

    config = {
        "configurable": {"thread_id": thread_id},
        "run_id": run_id,
        "run_name": f"aml_investigation_{alert_id}",
        "metadata": {"alert_id": alert_id, "user_id": user_id},
    }

    from app.aml.pipeline import get_compiled_aml_graph
    from app.agui.encoder import stream_graph_to_agui

    aml_graph = await get_compiled_aml_graph()

    async def event_gen():
        async for chunk in stream_graph_to_agui(
            aml_graph, aml_input, config,
            run_id=run_id, thread_id=thread_id,
        ):
            yield chunk

    return StreamingResponse(
        event_gen(), media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache", "X-Accel-Buffering": "no",
            "X-Thread-Id": thread_id, "X-Alert-Id": alert_id, "X-Run-Id": run_id,
        },
    )


# ---------------------------------------------------------------------------
# POST /aml/decision
# ---------------------------------------------------------------------------

@router.post("/decision")
async def aml_decision(
    request: AMLDecisionRequest,
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    """Submit investigator decision (APPROVE/DECLINE/HOLD) to resume the paused pipeline."""
    user_id = str(user.user_id)
    decision = request.decision.upper()
    if decision not in {"APPROVE", "DECLINE", "HOLD"}:
        raise HTTPException(status_code=400, detail="decision must be APPROVE, DECLINE, or HOLD.")

    resume_value = {
        "decision": decision, "investigator_id": user_id,
        "decision_status": request.decision_status,
        "rationale": request.rationale,
        "corrected_draft": request.corrected_draft or {},
        "alert_id": request.alert_id,
    }
    run_id = str(uuid.uuid4())

    from app.aml.pipeline import get_compiled_aml_graph
    from app.agui.encoder import stream_graph_to_agui

    aml_graph = await get_compiled_aml_graph()
    config = {
        "configurable": {"thread_id": request.thread_id},
        "run_name": f"aml_resume_{request.alert_id}",
        "metadata": {"alert_id": request.alert_id, "user_id": user_id, "resume": True},
    }

    async def resume_gen():
        async for chunk in stream_graph_to_agui(
            aml_graph, Command(resume=resume_value), config,
            run_id=run_id, thread_id=request.thread_id,
        ):
            yield chunk

    return StreamingResponse(
        resume_gen(), media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache", "X-Accel-Buffering": "no",
            "X-Thread-Id": request.thread_id, "X-Alert-Id": request.alert_id,
        },
    )


# ---------------------------------------------------------------------------
# POST /aml/chat — unified chat (alert_id → pipeline, else → LLM)
# ---------------------------------------------------------------------------

@router.post("/chat")
async def aml_chat(
    request: AMLChatRequest,
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    """
    Unified AML chat endpoint.
    - Message contains alert ID pattern → runs full AML pipeline (SSE)
    - Otherwise → LLM with AML-aware context prefix (SSE)
    """
    user_id = str(user.user_id)
    message = request.message.strip()
    thread_id = request.thread_id or str(uuid.uuid4())
    run_id = str(uuid.uuid4())
    alert_match = _ALERT_IN_MSG.search(message)

    from app.agui.encoder import stream_graph_to_agui

    if alert_match:
        alert_id = alert_match.group(1).upper()
        if not _ALERT_ID_PAT.match(alert_id):
            raise HTTPException(status_code=400, detail="Invalid alert_id format.")

        from app.aml.pipeline import get_compiled_aml_graph
        aml_graph = await get_compiled_aml_graph()
        aml_input = {
            "alert_id": alert_id, "investigator_id": user_id,
            "thread_id": thread_id,
            "messages": [HumanMessage(content=f"Investigate AML alert: {alert_id}")],
            "investigation_plan": None, "evidence": None, "timeline": None,
            "analytics": None, "findings": None, "draft": None, "validation": None,
            "validation_retry_count": 0, "hitl_decision": None,
            "pipeline_status": "running", "aml_ui_blocks": [], "audit_trail": None,
        }
        config = {
            "configurable": {"thread_id": thread_id},
            "run_id": run_id,
            "run_name": f"aml_investigation_{alert_id}",
            "metadata": {"alert_id": alert_id, "user_id": user_id},
        }
        async def pipeline_gen():
            async for chunk in stream_graph_to_agui(aml_graph, aml_input, config, run_id=run_id, thread_id=thread_id):
                yield chunk
        return StreamingResponse(pipeline_gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no",
                                          "X-Thread-Id": thread_id, "X-Alert-Id": alert_id})
    else:
        # Route to general LLM with AML context
        aml_prefix = (
            "You are an AML (Anti-Money Laundering) compliance expert assistant. "
            "Answer questions about AML regulations, typologies, compliance requirements, "
            "investigation procedures, and financial crime detection. "
            "Be concise, accurate, and cite relevant regulations where applicable.\n\n"
        )
        graph = deps.graph
        input_state = {
            "messages": [HumanMessage(content=aml_prefix + message)],
            "user_id": user_id, "thread_id": thread_id,
            "plan": [], "sub_results": {}, "long_term_context": {},
            "execution_context": {}, "next_agents": [], "ui_blocks": [],
            "final_response": "", "discernment_score": 1.0,
            "discernment_needs_human": False, "pending_approval": None,
        }
        config = {
            "configurable": {"thread_id": thread_id},
            "run_id": run_id, "run_name": f"aml_chat_llm_{thread_id[:8]}",
            "metadata": {"thread_id": thread_id, "user_id": user_id, "mode": "aml_chat"},
        }
        async def llm_gen():
            async for chunk in stream_graph_to_agui(graph, input_state, config, run_id=run_id, thread_id=thread_id):
                yield chunk
        return StreamingResponse(llm_gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no",
                                          "X-Thread-Id": thread_id})


# ---------------------------------------------------------------------------
# GET /aml/audit/{alert_id}
# ---------------------------------------------------------------------------

@router.get("/audit/{alert_id}")
async def aml_audit(
    alert_id: str,
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    """Return the full audit trail for an AML alert."""
    if not _ALERT_ID_PAT.match(alert_id):
        raise HTTPException(status_code=400, detail="Invalid alert_id format.")

    from app.aml.db import run_query
    async with deps.pool.connection() as conn:
        trail = await run_query(
            conn,
            "SELECT event_type, actor, workflow_step, outcome, occurred_at "
            "FROM aml_audit_log WHERE alert_id = %s ORDER BY occurred_at",
            (alert_id.upper(),),
        )
    return {"alert_id": alert_id.upper(), "audit_trail": trail, "count": len(trail)}


# ---------------------------------------------------------------------------
# GET /aml/draft/{alert_id}
# ---------------------------------------------------------------------------

@router.get("/draft/{alert_id}")
async def aml_draft(
    alert_id: str,
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    """Return all saved drafts for an AML alert."""
    if not _ALERT_ID_PAT.match(alert_id):
        raise HTTPException(status_code=400, detail="Invalid alert_id format.")

    from app.aml.db import list_drafts_for_alert
    async with deps.pool.connection() as conn:
        drafts = await list_drafts_for_alert(conn, alert_id.upper())
    latest = drafts[-1] if drafts else None
    return {"alert_id": alert_id.upper(), "drafts": drafts, "latest": latest}
