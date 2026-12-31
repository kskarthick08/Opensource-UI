"""AML Investigation Pipeline — full 8-stage LangGraph StateGraph.

Mirrors NTT_Data_Hackathon_27/backend/app/graph/subgraphs/aml/graph.py + nodes.py.

Graph topology:
  START
   → aml_intake          (scenario identification, audit trail)
   → aml_evidence        (fetch alert, customer, transactions)
   → aml_timeline        (transaction + alert history)
   → aml_analytics       (summary, velocity, structuring detection)
   → aml_investigation   (LLM assessment with citations)
   → aml_drafting        (LLM draft report + escalation check)
   → aml_validation      (structural validation, up to N retries)
      ├─ failed → aml_draft_fix → aml_validation (loop)
      └─ passed → aml_hitl
   → aml_hitl            (interrupt() — APPROVE / DECLINE / HOLD)
   → aml_finalize        (persist outcome, STR auto-population, funds action)
   → END
"""
from __future__ import annotations

import json
import logging
import re
import uuid
from datetime import date, timedelta
from typing import Annotated, Any, Optional

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import StateGraph, END, START
from langgraph.types import interrupt
from typing_extensions import TypedDict

from app.aml.db import (
    now_utc_iso, run_query, insert_rows, write_audit_row,
    save_draft, record_approval_decision, update_case_status,
)
from app.aml.governance import sanitize_evidence_for_prompt, evaluate_escalation
from app.agui.a2ui import aml_stage_card

log = logging.getLogger("moa.aml.pipeline")

# ---------------------------------------------------------------------------
# AML State
# ---------------------------------------------------------------------------

class AMLState(TypedDict, total=False):
    alert_id: str
    investigator_id: str
    thread_id: str
    messages: list
    investigation_plan: Optional[dict]
    evidence: Optional[dict]
    timeline: Optional[list]
    analytics: Optional[dict]
    findings: Optional[dict]
    draft: Optional[dict]
    validation: Optional[dict]
    validation_retry_count: int
    hitl_decision: Optional[dict]
    pipeline_status: str
    aml_ui_blocks: list
    audit_trail: Optional[list]
    primary_account_id: Optional[str]
    primary_customer_id: Optional[str]
    scenario_code: Optional[str]


# ---------------------------------------------------------------------------
# LLM factory for AML roles — uses Vertex AI (Gemini), never Ollama
# ---------------------------------------------------------------------------

async def _get_aml_llm(role: str = "aml_investigator"):
    from app.core.config import get_settings
    settings = get_settings()
    model_map = {
        "aml_investigator": settings.aml_investigation_model,
        "aml_drafter":      settings.aml_drafting_model,
    }
    model_name = model_map.get(role, settings.aml_orchestrator_model)
    project = settings.google_cloud_project
    if not project:
        raise RuntimeError(
            "GOOGLE_CLOUD_PROJECT is not set. AML roles require Vertex AI (Gemini)."
        )
    try:
        from langchain_google_vertexai import ChatVertexAI
        return ChatVertexAI(
            model_name=model_name, project=project,
            location=settings.google_cloud_location,
            temperature=0, max_output_tokens=4096,
        )
    except Exception as exc:
        raise RuntimeError(
            f"Could not initialise Vertex AI model '{model_name}' for role '{role}'. "
            f"Check GOOGLE_CLOUD_PROJECT, GOOGLE_CLOUD_LOCATION and ADC. Cause: {exc}"
        ) from exc


def _extract_json(text: str) -> dict:
    if not text:
        return {}
    try:
        return json.loads(text.strip())
    except (json.JSONDecodeError, TypeError):
        pass
    for pat in [r"```(?:json)?\s*(\{.*?\})\s*```", r"\{.*\}"]:
        m = re.search(pat, text, re.DOTALL)
        if m:
            candidate = m.group(1) if "```" in pat else m.group(0)
            try:
                return json.loads(candidate)
            except json.JSONDecodeError:
                pass
    return {}


# ---------------------------------------------------------------------------
# Stage 1 — Intake
# ---------------------------------------------------------------------------

async def aml_intake_node(state: AMLState) -> dict:
    alert_id = state.get("alert_id", "")
    log.info("aml_intake alert_id=%s", alert_id)

    llm = await _get_aml_llm("aml_investigator")
    prompt = (
        "You are the AML Investigation Intake Agent.\n"
        "Output ONLY a JSON object with keys:\n"
        "  alert_id (str), scenario_hint (str), collection_priorities (list[str]), proceed (bool).\n"
        "Do NOT fetch data or call tools."
    )
    resp = await llm.ainvoke([
        SystemMessage(content=prompt),
        HumanMessage(content=f"alert_id: {alert_id}"),
    ])
    plan = _extract_json(resp.content if hasattr(resp, "content") else str(resp))
    if not plan:
        plan = {
            "alert_id": alert_id,
            "scenario_hint": "AML alert — full evidence retrieval required.",
            "collection_priorities": ["alert details", "customer profile", "transactions"],
            "proceed": bool(alert_id),
        }

    return {
        "investigation_plan": plan,
        "audit_trail": [],
        "pipeline_status": "running",
        "aml_ui_blocks": [aml_stage_card("Intake", "completed", plan.get("scenario_hint", ""))],
    }


# ---------------------------------------------------------------------------
# Stage 2 — Evidence Retrieval
# ---------------------------------------------------------------------------

async def aml_evidence_node(state: AMLState) -> dict:
    from app.core.config import get_settings
    alert_id = state.get("alert_id", "")
    log.info("aml_evidence alert_id=%s", alert_id)
    settings = get_settings()

    # Fetch from local Postgres tables (synthetic bank data from migration 0008)
    async def _fetch_local(pool):
        async with pool.connection() as conn:
            alert_rows = await run_query(conn,
                "SELECT * FROM fraud_alerts WHERE alert_id = %s", (alert_id,))
            alert = alert_rows[0] if alert_rows else {"found": False, "alert_id": alert_id}

            cid = alert.get("primary_customer_id", "")
            sc  = alert.get("scenario_code", "")

            # Transactions linked to this alert
            txns = await run_query(conn,
                "SELECT t.* FROM bank_transactions t "
                "JOIN alert_transactions x ON x.transaction_id = t.transaction_id "
                "WHERE x.alert_id = %s", (alert_id,))

            # Prior alert outcomes for same customer
            prior = await run_query(conn,
                "SELECT o.* FROM aml_case_outcomes o "
                "JOIN fraud_alerts a ON a.alert_id = o.alert_id "
                "WHERE a.primary_customer_id = %s", (cid,)) if cid else []

            # Case operations (prior drafts)
            case_op = await run_query(conn,
                "SELECT * FROM aml_copilot_drafts WHERE alert_id = %s ORDER BY created_at DESC LIMIT 1",
                (alert_id,))

            return alert, cid, sc, txns, prior, case_op

    try:
        # Lazy import — pool is not in state, obtain from app state via config
        from app.db.pool import create_pool
        pool = create_pool(settings.database_url)
        await pool.open()
        alert, cid, sc, txns, prior, case_op = await _fetch_local(pool)
        await pool.close()
    except Exception as exc:
        log.warning("aml_evidence fetch_failed error=%s", str(exc)[:200])
        alert = {"found": False, "alert_id": alert_id}
        cid, sc, txns, prior, case_op = "", "", [], [], []

    gaps: list[str] = []
    if not alert.get("found") and alert.get("alert_id") == alert_id and not txns:
        gaps.append(f"Alert {alert_id} not found in local database.")

    evidence = {
        "alert": alert, "customer": {"customer_id": cid},
        "transactions": txns, "prior_alert_outcomes": prior,
        "case_operation": case_op[0] if case_op else {"found": False},
        "data_gaps": gaps, "retrieved_at": now_utc_iso(),
    }

    return {
        "evidence": evidence,
        "primary_customer_id": cid,
        "scenario_code": sc,
        "aml_ui_blocks": [aml_stage_card(
            "Evidence Retrieval", "completed",
            f"{len(txns)} txns | {len(prior)} prior | {len(gaps)} gaps",
        )],
    }


# ---------------------------------------------------------------------------
# Stage 3 — Timeline
# ---------------------------------------------------------------------------

async def aml_timeline_node(state: AMLState) -> dict:
    evidence = state.get("evidence") or {}
    txns = evidence.get("transactions") or []

    # Build timeline from transactions
    timeline_entries = []
    for t in txns:
        timeline_entries.append({
            "timestamp": str(t.get("tx_timestamp", "")),
            "type": "transaction",
            "description": f"{t.get('direction','?')} {t.get('amount','?')} via {t.get('channel','?')}",
            "transaction_id": t.get("transaction_id", ""),
        })
    # Sort by timestamp
    timeline_entries.sort(key=lambda e: str(e.get("timestamp") or ""))

    return {
        "timeline": timeline_entries,
        "aml_ui_blocks": [aml_stage_card(
            "Timeline", "completed", f"{len(timeline_entries)} entries",
        )],
    }


# ---------------------------------------------------------------------------
# Stage 4 — Analytics
# ---------------------------------------------------------------------------

async def aml_analytics_node(state: AMLState) -> dict:
    evidence = state.get("evidence") or {}
    txns = evidence.get("transactions") or []

    total_amount = sum(float(t.get("amount", 0) or 0) for t in txns)
    credit = sum(float(t.get("amount", 0) or 0) for t in txns if t.get("direction") == "CREDIT")
    debit  = sum(float(t.get("amount", 0) or 0) for t in txns if t.get("direction") == "DEBIT")

    # Structuring: multiple transactions just below 10 lakh INR (PAN threshold)
    pan_threshold = 10_00_000.0
    near_threshold = [t for t in txns if float(t.get("amount", 0) or 0) >= pan_threshold * 0.85 and
                      float(t.get("amount", 0) or 0) < pan_threshold and not t.get("pan_provided")]
    is_structuring = len(near_threshold) >= 3

    analytics = {
        "transaction_summary_v1": {
            "total_amount": total_amount,
            "credit_total": credit,
            "debit_total": debit,
            "transaction_count": len(txns),
        },
        "velocity_summary_v1": {
            "daily_avg_amount": total_amount / 30 if txns else 0,
        },
        "structuring_detection_v1": {
            "is_flagged": is_structuring,
            "near_threshold_count": len(near_threshold),
        },
    }

    return {
        "analytics": analytics,
        "aml_ui_blocks": [aml_stage_card(
            "Analytics", "completed",
            f"Total INR {total_amount:,.2f} | Structuring: {is_structuring}",
        )],
    }


# ---------------------------------------------------------------------------
# Stage 5 — Investigation Assessment
# ---------------------------------------------------------------------------

async def aml_investigation_node(state: AMLState) -> dict:
    log.info("aml_investigation alert_id=%s", state.get("alert_id"))
    llm = await _get_aml_llm("aml_investigator")

    evidence = state.get("evidence") or {}
    analytics = state.get("analytics") or {}
    safe_ev = sanitize_evidence_for_prompt(evidence)

    ev_txt  = json.dumps(safe_ev, default=str)[:3000]
    an_txt  = json.dumps(analytics, default=str)[:2000]

    prompt = (
        "You are the AML Investigation Agent.\n"
        "Evaluate the evidence and analytics. Output ONLY a JSON object with:\n"
        "  observations: list of {finding, evidence_ids, calculation_reference}\n"
        "  mitigating_factors: list of {finding, evidence_ids}\n"
        "  missing_information: list of str\n"
        "  recommended_next_step: one of 'Human review','Escalate','Close - No action','Request more information'\n\n"
        "Rules:\n"
        "- Each observation MUST cite at least one evidence_id.\n"
        "- Do NOT decide final disposition.\n"
        f"Evidence:\n{ev_txt}\n\nAnalytics:\n{an_txt}"
    )
    resp = await llm.ainvoke([SystemMessage(content=prompt)])
    findings = _extract_json(resp.content if hasattr(resp, "content") else str(resp))
    if not findings:
        findings = {
            "observations": [],
            "mitigating_factors": [],
            "missing_information": ["LLM did not return structured findings."],
            "recommended_next_step": "Human review",
        }

    return {
        "findings": findings,
        "aml_ui_blocks": [aml_stage_card(
            "Investigation", "completed",
            f"{len(findings.get('observations', []))} observations | "
            f"Recommended: {findings.get('recommended_next_step', '')}",
        )],
    }


# ---------------------------------------------------------------------------
# Stage 6 — Drafting
# ---------------------------------------------------------------------------

async def aml_drafting_node(state: AMLState) -> dict:
    alert_id = state.get("alert_id", "")
    log.info("aml_drafting alert_id=%s", alert_id)
    llm = await _get_aml_llm("aml_drafter")

    findings = state.get("findings") or {}
    evidence = state.get("evidence") or {}
    analytics = state.get("analytics") or {}

    triggered_rules = evaluate_escalation(evidence, analytics, {"missing_information": findings.get("missing_information", [])})
    recommended = findings.get("recommended_next_step", "Human review")
    if triggered_rules:
        recommended = "Escalate"
        log.warning("aml_drafting escalation rules triggered=%s", triggered_rules)

    findings_txt = json.dumps(findings, default=str)[:2000]
    prompt = (
        "You are the AML Drafting Agent.\n"
        "Assemble a final InvestigationOutput JSON with EXACTLY these keys:\n"
        "  alert_id, observations, mitigating_factors, missing_information,\n"
        "  recommended_next_step, decision_status (always 'PENDING_REVIEW')\n\n"
        "Rules:\n"
        "- Always set decision_status to 'PENDING_REVIEW'.\n"
        "- Do not alter factual content.\n\n"
        f"Alert ID: {alert_id}\nRecommended: {recommended}\nFindings:\n{findings_txt}\n\nOutput ONLY the JSON."
    )
    resp = await llm.ainvoke([SystemMessage(content=prompt)])
    draft_data = _extract_json(resp.content if hasattr(resp, "content") else str(resp))
    if not draft_data:
        draft_data = {
            "alert_id": alert_id,
            "observations": findings.get("observations", []),
            "mitigating_factors": findings.get("mitigating_factors", []),
            "missing_information": findings.get("missing_information", []),
            "recommended_next_step": recommended,
            "decision_status": "PENDING_REVIEW",
        }
    draft_data["alert_id"] = alert_id
    draft_data["decision_status"] = "PENDING_REVIEW"
    draft_data["recommended_next_step"] = recommended

    # Persist draft to Postgres
    try:
        from app.db.pool import create_pool
        from app.core.config import get_settings
        pool = create_pool(get_settings().database_url)
        await pool.open()
        async with pool.connection() as conn:
            result = await save_draft(
                conn, alert_id=alert_id,
                observations=draft_data.get("observations", []),
                mitigating_factors=draft_data.get("mitigating_factors", []),
                missing_information=draft_data.get("missing_information", []),
                recommended_next_step=recommended,
            )
        await pool.close()
        draft_data["draft_id"] = result["draft_id"]
    except Exception as exc:
        log.warning("aml_drafting_save_failed error=%s", str(exc)[:200])
        draft_data["draft_id"] = str(uuid.uuid4())

    return {
        "draft": draft_data,
        "aml_ui_blocks": [aml_stage_card(
            "Drafting", "completed",
            f"Draft {draft_data.get('draft_id', '')[:8]} | {recommended}",
        )],
    }


# ---------------------------------------------------------------------------
# Stage 7 — Validation loop
# ---------------------------------------------------------------------------

async def aml_validation_node(state: AMLState) -> dict:
    draft = state.get("draft") or {}
    retry = state.get("validation_retry_count", 0)
    log.info("aml_validation alert_id=%s retry=%d", state.get("alert_id"), retry)

    errors: list[str] = []
    if not draft.get("alert_id"):
        errors.append("Missing alert_id in draft.")
    if not draft.get("observations"):
        errors.append("No observations in draft.")
    if draft.get("decision_status") != "PENDING_REVIEW":
        errors.append("decision_status must be PENDING_REVIEW.")

    # ESC-005: validation errors trigger escalation
    triggered: list[str] = []
    if errors:
        triggered.append("ESC-005")

    is_valid = len(errors) == 0
    validation = {"is_valid": is_valid, "errors": errors, "triggered_rules": triggered}

    return {
        "validation": validation,
        "aml_ui_blocks": [aml_stage_card(
            "Validation",
            "completed" if is_valid else "failed",
            f"Valid: {is_valid} | Errors: {len(errors)}",
        )],
    }


def route_aml_validation(state: AMLState) -> str:
    from app.core.config import get_settings
    validation = state.get("validation") or {}
    retry_count = state.get("validation_retry_count", 0)
    max_retries = get_settings().aml_validation_max_retries
    if not validation.get("is_valid") and retry_count < max_retries:
        return "aml_draft_fix"
    return "aml_hitl"


async def aml_draft_fix_node(state: AMLState) -> dict:
    """Auto-fix a failed draft based on validation errors."""
    alert_id = state.get("alert_id", "")
    llm = await _get_aml_llm("aml_drafter")
    draft = state.get("draft") or {}
    validation = state.get("validation") or {}
    errors = validation.get("errors", [])
    retry_count = state.get("validation_retry_count", 0)

    errors_txt = "\n".join(f"- {e}" for e in errors)
    draft_txt = json.dumps(draft, default=str)[:2000]
    prompt = (
        "You are the AML Draft Fix Agent. The previous draft failed validation.\n"
        "Fix ONLY the structural errors listed below. Do NOT invent evidence.\n"
        "Set decision_status to 'PENDING_REVIEW'. Output ONLY the corrected JSON.\n\n"
        f"Errors:\n{errors_txt}\n\nDraft:\n{draft_txt}"
    )
    resp = await llm.ainvoke([SystemMessage(content=prompt)])
    fixed = _extract_json(resp.content if hasattr(resp, "content") else str(resp))
    if not fixed:
        fixed = dict(draft)
    fixed["decision_status"] = "PENDING_REVIEW"
    fixed["alert_id"] = alert_id

    # Persist fixed draft
    try:
        from app.db.pool import create_pool
        from app.core.config import get_settings
        pool = create_pool(get_settings().database_url)
        await pool.open()
        async with pool.connection() as conn:
            result = await save_draft(
                conn, alert_id=alert_id,
                observations=fixed.get("observations", []),
                mitigating_factors=fixed.get("mitigating_factors", []),
                missing_information=fixed.get("missing_information", []),
                recommended_next_step=fixed.get("recommended_next_step", "Human review"),
            )
        await pool.close()
        fixed["draft_id"] = result["draft_id"]
    except Exception:
        fixed["draft_id"] = str(uuid.uuid4())

    return {"draft": fixed, "validation_retry_count": retry_count + 1}


# ---------------------------------------------------------------------------
# Stage 8 — HITL gate
# ---------------------------------------------------------------------------

async def aml_hitl_node(state: AMLState) -> dict:
    """Suspend pipeline for investigator review: APPROVE / DECLINE / HOLD."""
    alert_id = state.get("alert_id", "")
    draft = state.get("draft") or {}
    log.info("aml_hitl: pausing for human review alert_id=%s", alert_id)

    # Write audit row
    try:
        from app.db.pool import create_pool
        from app.core.config import get_settings
        pool = create_pool(get_settings().database_url)
        await pool.open()
        async with pool.connection() as conn:
            await write_audit_row(conn, alert_id=alert_id, event_type="PENDING_HITL_REVIEW",
                                  actor="aml_pipeline", workflow_step="hitl",
                                  outcome="Validated draft ready for investigator review.")
        await pool.close()
    except Exception:
        pass

    approval_payload = {
        "type": "aml_approval_request",
        "alert_id": alert_id,
        "draft": draft,
        "timeline_count": len(state.get("timeline") or []),
        "analytics": state.get("analytics") or {},
        "findings": state.get("findings") or {},
        "validation": state.get("validation") or {},
        "valid_decisions": ["APPROVE", "DECLINE", "HOLD"],
    }

    # LangGraph interrupt() — graph pauses here
    decision = interrupt(approval_payload)

    return {
        "hitl_decision": decision,
        "pipeline_status": "pending_review",
        "aml_ui_blocks": [aml_stage_card(
            "HITL Review", "pending",
            f"Awaiting investigator decision for alert {alert_id}",
        )],
    }


# ---------------------------------------------------------------------------
# Stage 9 — Finalize
# ---------------------------------------------------------------------------

async def aml_finalize_node(state: AMLState) -> dict:
    """
    Deterministic finalizer: maps decision → decision_status, persists outcome,
    auto-populates STR when SAR is indicated, updates case status.
    """
    alert_id = state.get("alert_id", "")
    hitl_decision = state.get("hitl_decision") or {}
    draft = state.get("draft") or {}
    investigator_id = hitl_decision.get("investigator_id") or state.get("investigator_id", "unknown")
    decision = str(hitl_decision.get("decision", "HOLD")).upper()
    rationale = hitl_decision.get("rationale", "No rationale provided.")
    corrected_draft = hitl_decision.get("corrected_draft") or draft

    _status_map = {
        ("APPROVE", "Escalate"): "Approved - Escalate",
        ("APPROVE", "Close - No action"): "Approved - Close",
        ("DECLINE", ""): "Declined - No action",
        ("HOLD", ""): "On Hold - Awaiting Additional Information",
    }
    recommended = draft.get("recommended_next_step", "Human review")
    decision_status = _status_map.get(
        (decision, recommended),
        _status_map.get((decision, ""), "On Hold - Awaiting Additional Information"),
    )
    if decision == "APPROVE" and "SAR" in rationale.upper():
        decision_status = "Approved - SAR filed"
    submitted_status = str(hitl_decision.get("decision_status") or "").strip()
    if submitted_status:
        decision_status = submitted_status

    outcome_id = str(uuid.uuid4())

    try:
        from app.db.pool import create_pool
        from app.core.config import get_settings
        pool = create_pool(get_settings().database_url)
        await pool.open()
        async with pool.connection() as conn:
            # Record decision in drafts
            await record_approval_decision(conn, alert_id=alert_id, investigator_id=investigator_id,
                                           decision_status=decision_status, rationale=rationale,
                                           corrected_draft=corrected_draft)
            # Update case status
            await update_case_status(conn, alert_id, decision, investigator_id, decision_status)

            # Persist case outcome
            await insert_rows(conn, "aml_case_outcomes", [{
                "outcome_id": outcome_id, "alert_id": alert_id,
                "session_id": state.get("thread_id", ""),
                "draft_id": draft.get("draft_id", ""),
                "investigator_id": investigator_id,
                "decision": decision, "decision_status": decision_status,
                "rationale": rationale[:2000],
                "idempotency_key": f"{alert_id}:{investigator_id}:{decision}",
            }])

            # STR auto-population when SAR indicated
            if "SAR" in decision_status.upper() or "SAR" in rationale.upper():
                due = (date.today() + timedelta(days=7)).isoformat()
                await insert_rows(conn, "regulatory_reports", [{
                    "alert_id": alert_id, "report_type": "STR", "status": "DRAFT",
                    "narrative": rationale[:4000], "due_date": due, "created_by": investigator_id,
                }])
                await write_audit_row(conn, alert_id=alert_id, event_type="STR_DRAFT_CREATED",
                                      actor=investigator_id, workflow_step="finalize",
                                      outcome=f"STR draft created, due {due}")

            # Final audit row
            await write_audit_row(conn, alert_id=alert_id,
                                  event_type=f"CASE_{decision}ED",
                                  actor=investigator_id, workflow_step="finalize",
                                  outcome=f"{decision_status}: {rationale[:200]}")
        await pool.close()
    except Exception as exc:
        log.warning("aml_finalize_failed error=%s", str(exc)[:200])

    final_result = {
        "outcome_id": outcome_id, "alert_id": alert_id,
        "decision": decision, "decision_status": decision_status,
        "investigator_id": investigator_id, "decided_at": now_utc_iso(),
    }

    return {
        "pipeline_status": "completed",
        "hitl_decision": {**hitl_decision, **final_result},
        "aml_ui_blocks": [aml_stage_card("Finalized", "completed", f"Decision: {decision_status}")],
    }


# ---------------------------------------------------------------------------
# Build the compiled AML graph
# ---------------------------------------------------------------------------

def build_aml_graph() -> StateGraph:
    g = StateGraph(AMLState)

    g.add_node("aml_intake",        aml_intake_node)
    g.add_node("aml_evidence",       aml_evidence_node)
    g.add_node("aml_timeline",       aml_timeline_node)
    g.add_node("aml_analytics",      aml_analytics_node)
    g.add_node("aml_investigation",  aml_investigation_node)
    g.add_node("aml_drafting",       aml_drafting_node)
    g.add_node("aml_validation",     aml_validation_node)
    g.add_node("aml_draft_fix",      aml_draft_fix_node)
    g.add_node("aml_hitl",           aml_hitl_node)
    g.add_node("aml_finalize",       aml_finalize_node)

    g.add_edge(START, "aml_intake")
    g.add_edge("aml_intake",       "aml_evidence")
    g.add_edge("aml_evidence",     "aml_timeline")
    g.add_edge("aml_timeline",     "aml_analytics")
    g.add_edge("aml_analytics",    "aml_investigation")
    g.add_edge("aml_investigation","aml_drafting")
    g.add_edge("aml_drafting",     "aml_validation")
    g.add_conditional_edges(
        "aml_validation", route_aml_validation,
        {"aml_draft_fix": "aml_draft_fix", "aml_hitl": "aml_hitl"},
    )
    g.add_edge("aml_draft_fix", "aml_validation")
    g.add_edge("aml_hitl",      "aml_finalize")
    g.add_edge("aml_finalize",  END)

    return g


# Singleton compiled graph
_compiled_aml_graph = None


async def get_compiled_aml_graph():
    """Return the singleton compiled AML subgraph with LangGraph checkpointer."""
    global _compiled_aml_graph
    if _compiled_aml_graph is None:
        try:
            from app.main import _setup_checkpointer
            from app.core.config import get_settings
            settings = get_settings()
            saver, pool = await _setup_checkpointer(settings.checkpoint_dsn)
            _compiled_aml_graph = build_aml_graph().compile(checkpointer=saver)
        except Exception:
            _compiled_aml_graph = build_aml_graph().compile()
        log.info("AML pipeline graph compiled.")
    return _compiled_aml_graph


# Pre-compiled subgraph for embedding in the main supervisor graph
aml_subgraph = build_aml_graph().compile()
