"""AML database helpers — Postgres queries for the AML pipeline.

Uses the same psycopg3 async connection pool as the rest of the MOA backend.
"""
from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

log = logging.getLogger("moa.aml.db")


def now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def run_query(conn, sql: str, params: tuple = ()) -> list[dict]:
    """Execute a SELECT query and return all rows as dicts."""
    try:
        cur = await conn.execute(sql, params)
        rows = await cur.fetchall()
        return [dict(r) for r in rows]
    except Exception as exc:
        log.warning("aml_run_query_failed sql=%s error=%s", sql[:80], str(exc)[:200])
        return []


async def insert_rows(conn, table: str, rows: list[dict]) -> None:
    """Bulk-insert dicts into a table using psycopg3."""
    if not rows:
        return
    keys = list(rows[0].keys())
    cols = ", ".join(keys)
    placeholders = ", ".join("%s" for _ in keys)
    sql = f"INSERT INTO {table} ({cols}) VALUES ({placeholders}) ON CONFLICT DO NOTHING"
    try:
        for row in rows:
            vals = [json.dumps(v) if isinstance(v, (dict, list)) else v for v in row.values()]
            await conn.execute(sql, vals)
    except Exception as exc:
        log.warning("aml_insert_rows_failed table=%s error=%s", table, str(exc)[:200])


async def write_audit_row(
    conn,
    *,
    alert_id: str,
    event_type: str,
    actor: str = "system",
    workflow_step: Optional[str] = None,
    outcome: Optional[str] = None,
) -> None:
    """Append a row to aml_audit_log."""
    try:
        await conn.execute(
            "INSERT INTO aml_audit_log (alert_id, event_type, actor, workflow_step, outcome) "
            "VALUES (%s, %s, %s, %s, %s)",
            (alert_id, event_type, actor, workflow_step, outcome),
        )
    except Exception as exc:
        log.warning("aml_write_audit_failed alert_id=%s error=%s", alert_id, str(exc)[:200])


async def save_draft(
    conn,
    *,
    alert_id: str,
    observations: list,
    mitigating_factors: list,
    missing_information: list,
    recommended_next_step: str,
    decision_status: str = "PENDING_REVIEW",
) -> dict:
    """Insert a new draft and return {draft_id, created_at}."""
    draft_id = str(uuid.uuid4())
    try:
        await conn.execute(
            "INSERT INTO aml_copilot_drafts "
            "(draft_id, alert_id, observations, mitigating_factors, missing_information, recommended_next_step, decision_status) "
            "VALUES (%s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s, %s)",
            (
                draft_id, alert_id,
                json.dumps(observations), json.dumps(mitigating_factors),
                json.dumps(missing_information), recommended_next_step, decision_status,
            ),
        )
    except Exception as exc:
        log.warning("aml_save_draft_failed alert_id=%s error=%s", alert_id, str(exc)[:200])
    return {"draft_id": draft_id, "created_at": now_utc_iso()}


async def list_drafts_for_alert(conn, alert_id: str) -> list[dict]:
    return await run_query(
        conn,
        "SELECT * FROM aml_copilot_drafts WHERE alert_id = %s ORDER BY created_at",
        (alert_id,),
    )


async def record_approval_decision(
    conn,
    *,
    alert_id: str,
    investigator_id: str,
    decision_status: str,
    rationale: str,
    corrected_draft: Optional[dict] = None,
) -> None:
    """Record the final decision in aml_copilot_drafts."""
    try:
        await conn.execute(
            "UPDATE aml_copilot_drafts SET decision_status = %s "
            "WHERE alert_id = %s AND decision_status = 'PENDING_REVIEW' "
            "AND draft_id = (SELECT draft_id FROM aml_copilot_drafts WHERE alert_id = %s ORDER BY created_at DESC LIMIT 1)",
            (decision_status, alert_id, alert_id),
        )
    except Exception as exc:
        log.warning("aml_record_approval_failed alert_id=%s error=%s", alert_id, str(exc)[:200])


async def update_case_status(conn, alert_id: str, decision: str, investigator_id: str, decision_status: str) -> None:
    """Update fraud_alerts status after a decision."""
    status_map = {"APPROVE": "DECIDED", "DECLINE": "DECIDED", "HOLD": "IN_PROGRESS"}
    new_status = status_map.get(decision.upper(), "IN_PROGRESS")
    try:
        await conn.execute(
            "UPDATE fraud_alerts SET status = %s, updated_at = now() WHERE alert_id = %s",
            (new_status, alert_id),
        )
    except Exception as exc:
        log.warning("aml_update_case_status_failed alert_id=%s error=%s", alert_id, str(exc)[:200])
