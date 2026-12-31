"""Officer Workbench API — alert queue, case detail, KPIs, live feed, simulation, metrics.

Mirrors NTT_Data_Hackathon_27/backend/app/api/bank.py adapted for MOA's psycopg3 pool.
Read-only except /workbench/sim/run-now. Decisions go through POST /aml/decision.

Endpoints:
  GET  /workbench/alerts               — alert queue with filters
  GET  /workbench/alerts/{alert_id}    — case detail (alert + txns + draft + audit)
  GET  /workbench/kpis                 — KPI dashboard
  GET  /workbench/feed                 — live transaction feed
  GET  /workbench/sim/status           — simulation run history
  POST /workbench/sim/run-now          — manually trigger a simulation tick
  GET  /workbench/metrics/scenarios    — per-scenario detection metrics
"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.deps import current_user, Deps, get_deps

log = logging.getLogger("moa.api.workbench")
router = APIRouter(prefix="/workbench", tags=["workbench"])


@router.get("/alerts")
async def list_alerts(
    status: Optional[str] = None,
    scenario: Optional[str] = None,
    limit: int = Query(50, ge=1, le=200),
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    """Return alert queue ordered by severity then recency."""
    where = ["1=1"]
    params: list = []
    if status:
        where.append("status = %s")
        params.append(status)
    if scenario:
        where.append("scenario_code = %s")
        params.append(scenario)
    params.append(limit)

    async with deps.pool.connection() as conn:
        rows = await (await conn.execute(
            f"SELECT alert_id, scenario_code, severity, level, status, primary_account_id, summary, "
            f"thread_id, attempts, last_error, sla_deadline, created_at, "
            f"(sla_deadline IS NOT NULL AND sla_deadline < now() AND status NOT IN ('DECIDED','CLOSED')) AS sla_breached "
            f"FROM fraud_alerts WHERE {' AND '.join(where)} "
            f"ORDER BY CASE severity WHEN 'CRITICAL' THEN 0 WHEN 'HIGH' THEN 1 WHEN 'MEDIUM' THEN 2 ELSE 3 END, "
            f"created_at DESC LIMIT %s",
            tuple(params),
        )).fetchall()
    return {"alerts": [dict(r) for r in rows], "count": len(rows)}


@router.get("/alerts/{alert_id}")
async def alert_detail(
    alert_id: str,
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    """Return case detail: alert + transactions + latest draft + audit trail."""
    async with deps.pool.connection() as conn:
        alert_rows = await (await conn.execute(
            "SELECT * FROM fraud_alerts WHERE alert_id = %s", (alert_id,)
        )).fetchall()
        if not alert_rows:
            raise HTTPException(status_code=404, detail="Alert not found.")

        txs = await (await conn.execute(
            "SELECT t.transaction_id, t.tx_timestamp, t.account_id, t.direction, t.amount, "
            "t.channel, t.depositor_name, t.branch_code, t.pan_provided, t.hold_status, t.hold_reason "
            "FROM bank_transactions t "
            "JOIN alert_transactions x ON x.transaction_id = t.transaction_id "
            "WHERE x.alert_id = %s ORDER BY t.tx_timestamp",
            (alert_id,),
        )).fetchall()

        draft = await (await conn.execute(
            "SELECT * FROM aml_copilot_drafts WHERE alert_id = %s ORDER BY created_at DESC LIMIT 1",
            (alert_id,),
        )).fetchone()

        audit = await (await conn.execute(
            "SELECT event_type, actor, occurred_at, workflow_step, outcome "
            "FROM aml_audit_log WHERE alert_id = %s ORDER BY occurred_at",
            (alert_id,),
        )).fetchall()

    return {
        "alert": dict(alert_rows[0]),
        "transactions": [dict(r) for r in txs],
        "latest_draft": dict(draft) if draft else None,
        "audit": [dict(r) for r in audit],
    }


@router.get("/kpis")
async def kpis(
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    """Return KPI dashboard: alerts by status, held funds total, SLA breach count."""
    async with deps.pool.connection() as conn:
        by_status = await (await conn.execute(
            "SELECT status, COUNT(*) AS n FROM fraud_alerts GROUP BY status"
        )).fetchall()

        held_row = await (await conn.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(amount), 0) AS amount "
            "FROM bank_transactions WHERE hold_status IN ('HELD','HELD_OUT')"
        )).fetchone()

        breached_row = await (await conn.execute(
            "SELECT COUNT(*) AS n FROM fraud_alerts "
            "WHERE sla_deadline < now() AND status NOT IN ('DECIDED','CLOSED')"
        )).fetchone()

    return {
        "alerts_by_status": {r["status"]: r["n"] for r in by_status},
        "held": dict(held_row) if held_row else {"n": 0, "amount": 0},
        "sla_breached": breached_row["n"] if breached_row else 0,
    }


@router.get("/feed")
async def feed(
    limit: int = Query(30, ge=1, le=200),
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    """Return live transaction feed (newest first)."""
    async with deps.pool.connection() as conn:
        rows = await (await conn.execute(
            "SELECT transaction_id, tx_timestamp, account_id, direction, amount, channel, hold_status "
            "FROM bank_transactions ORDER BY created_at DESC LIMIT %s",
            (limit,),
        )).fetchall()
    return {"transactions": [dict(r) for r in rows]}


@router.get("/sim/status")
async def sim_status(
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    """Return last 10 simulation run records."""
    async with deps.pool.connection() as conn:
        rows = await (await conn.execute(
            "SELECT run_id, started_at, finished_at, trigger, stats "
            "FROM simulation_runs ORDER BY started_at DESC LIMIT 10"
        )).fetchall()
    return {"recent_runs": [dict(r) for r in rows]}


# NOTE: Bank transaction simulator has been intentionally removed.
# The workbench is read-only. Alerts and transactions are populated
# by real or externally-provided data feeds, not by an internal simulator.


@router.get("/metrics/scenarios")
async def scenario_metrics(
    user=Depends(current_user),
    deps: Deps = Depends(get_deps),
):
    """Per-scenario detection vs injected labels; false positive rate."""
    async with deps.pool.connection() as conn:
        rows = await (await conn.execute(
            """
            SELECT
              a.scenario_code,
              COUNT(*) AS total_alerts,
              COUNT(*) FILTER (WHERE a.status IN ('DECIDED','CLOSED')) AS decided,
              COUNT(*) FILTER (WHERE a.status = 'OPEN') AS open_alerts,
              AVG(EXTRACT(EPOCH FROM (a.updated_at - a.created_at))/3600)::numeric(10,2) AS avg_resolution_hours
            FROM fraud_alerts a
            GROUP BY a.scenario_code ORDER BY total_alerts DESC
            """
        )).fetchall()
    return {"scenarios": [dict(r) for r in rows]}
