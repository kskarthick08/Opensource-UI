"""Bank MCP server — FastMCP server exposing bank alert and transaction data.

Mirrors NTT_Data_Hackathon_27/services/bank-mcp/bank_mcp/server.py
adapted for MOA's uv workspace and tool-token auth pattern.

Tools:
  get_alert           — fetch a fraud alert by alert_id
  list_alerts         — list fraud alerts with optional filters
  get_transactions    — fetch transactions linked to an alert
  get_case_summary    — combined alert + transactions + latest draft
  apply_hold          — place a transaction on hold (write action)
  release_hold        — release a held transaction (write action)
"""
from __future__ import annotations

import json
import os
import logging
from typing import Optional

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

log = logging.getLogger("moa.bank_mcp")

mcp = FastMCP(
    "bank",
    instructions=(
        "Access bank fraud alerts and transactions. "
        "Use get_alert to fetch alert details, get_transactions for linked transactions, "
        "and get_case_summary for a full case view. "
        "apply_hold and release_hold require the 'bank:write' scope."
    ),
)

SECRET = os.environ.get("TOOL_TOKEN_SECRET", "")
DATABASE_URL = os.environ.get("DATABASE_URL", "")


# ---------------------------------------------------------------------------
# DB helper — synchronous psycopg3 for FastMCP (sync tool functions)
# ---------------------------------------------------------------------------

def _db_query(sql: str, params: tuple = ()) -> list[dict]:
    """Execute a query against the bank database and return dict rows."""
    if not DATABASE_URL:
        return []
    try:
        import psycopg
        from psycopg.rows import dict_row
        with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
            return conn.execute(sql, params).fetchall()
    except Exception as exc:
        log.warning("bank_mcp_db_query_failed sql=%s error=%s", sql[:60], str(exc)[:200])
        return []


def _db_execute(sql: str, params: tuple = ()) -> int:
    """Execute a write statement and return rowcount."""
    if not DATABASE_URL:
        return 0
    try:
        import psycopg
        with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
            return conn.execute(sql, params).rowcount
    except Exception as exc:
        log.warning("bank_mcp_db_execute_failed sql=%s error=%s", sql[:60], str(exc)[:200])
        return 0


# ---------------------------------------------------------------------------
# Auth helper
# ---------------------------------------------------------------------------

def _require(scope: Optional[str] = None) -> dict:
    if not SECRET:
        return {}
    try:
        from moa_mcp_common.auth import claims
        c = claims(SECRET)
        if scope and scope not in c.get("scopes", []):
            raise ToolError(f"Missing scope: {scope}")
        return c
    except ToolError:
        raise
    except Exception:
        return {}


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

@mcp.tool()
def get_alert(alert_id: str) -> dict:
    """
    Fetch a fraud alert by alert_id.
    Returns alert details including severity, status, scenario_code and SLA deadline.
    """
    _require()
    rows = _db_query("SELECT * FROM fraud_alerts WHERE alert_id = %s", (alert_id.upper(),))
    if not rows:
        return {"found": False, "alert_id": alert_id}
    row = {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in rows[0].items()}
    row["found"] = True
    return row


@mcp.tool()
def list_alerts(
    status: Optional[str] = None,
    scenario: Optional[str] = None,
    limit: int = 20,
) -> list[dict]:
    """
    List fraud alerts with optional status and scenario filters.
    Returns up to `limit` alerts ordered by severity then creation time.
    """
    _require()
    where = ["1=1"]
    params: list = []
    if status:
        where.append("status = %s")
        params.append(status)
    if scenario:
        where.append("scenario_code = %s")
        params.append(scenario)
    params.append(min(limit, 100))

    rows = _db_query(
        f"SELECT alert_id, scenario_code, severity, status, primary_account_id, summary, created_at "
        f"FROM fraud_alerts WHERE {' AND '.join(where)} "
        f"ORDER BY CASE severity WHEN 'CRITICAL' THEN 0 WHEN 'HIGH' THEN 1 ELSE 2 END, created_at DESC "
        f"LIMIT %s",
        tuple(params),
    )
    return [{k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in r.items()} for r in rows]


@mcp.tool()
def get_transactions(alert_id: str) -> list[dict]:
    """
    Fetch all transactions linked to a fraud alert.
    Returns transaction details including amount, direction, channel and hold status.
    """
    _require()
    rows = _db_query(
        "SELECT t.transaction_id, t.tx_timestamp, t.account_id, t.direction, t.amount, "
        "t.channel, t.depositor_name, t.pan_provided, t.hold_status, t.hold_reason "
        "FROM bank_transactions t "
        "JOIN alert_transactions x ON x.transaction_id = t.transaction_id "
        "WHERE x.alert_id = %s ORDER BY t.tx_timestamp",
        (alert_id.upper(),),
    )
    return [{k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in r.items()} for r in rows]


@mcp.tool()
def get_case_summary(alert_id: str) -> dict:
    """
    Fetch a complete case summary: alert details, linked transactions, latest draft and audit trail.
    Use this for a full picture of an AML investigation case.
    """
    _require()
    alert = get_alert(alert_id)
    transactions = get_transactions(alert_id)

    drafts = _db_query(
        "SELECT draft_id, recommended_next_step, decision_status, created_at "
        "FROM aml_copilot_drafts WHERE alert_id = %s ORDER BY created_at DESC LIMIT 1",
        (alert_id.upper(),),
    )
    latest_draft = {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in drafts[0].items()} if drafts else None

    audit = _db_query(
        "SELECT event_type, actor, workflow_step, outcome, occurred_at "
        "FROM aml_audit_log WHERE alert_id = %s ORDER BY occurred_at DESC LIMIT 10",
        (alert_id.upper(),),
    )
    audit_rows = [{k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in r.items()} for r in audit]

    return {
        "alert": alert,
        "transactions": transactions,
        "transaction_count": len(transactions),
        "latest_draft": latest_draft,
        "recent_audit": audit_rows,
    }


@mcp.tool()
def apply_hold(transaction_id: str, reason: str) -> dict:
    """
    Place a bank transaction on HELD status to prevent disbursement.
    Requires the 'bank:write' scope.
    """
    _require("bank:write")
    n = _db_execute(
        "UPDATE bank_transactions SET hold_status = 'HELD', hold_reason = %s WHERE transaction_id = %s",
        (reason[:200], transaction_id),
    )
    return {"transaction_id": transaction_id, "held": n > 0, "reason": reason}


@mcp.tool()
def release_hold(transaction_id: str, reason: str) -> dict:
    """
    Release a held transaction and set hold_status to RELEASED.
    Requires the 'bank:write' scope.
    """
    _require("bank:write")
    n = _db_execute(
        "UPDATE bank_transactions SET hold_status = 'RELEASED', hold_reason = %s WHERE transaction_id = %s",
        (reason[:200], transaction_id),
    )
    return {"transaction_id": transaction_id, "released": n > 0, "reason": reason}


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------

@mcp.custom_route("/healthz", methods=["GET"])
async def healthz(_):
    from starlette.responses import JSONResponse
    db_ok = len(_db_query("SELECT 1 AS ok")) > 0
    return JSONResponse({"status": "ok" if db_ok else "db_unavailable", "db": db_ok})


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    mcp.run(
        transport="streamable-http",
        host=os.getenv("MCP_HOST", "0.0.0.0"),
        port=int(os.getenv("MCP_PORT", "8105")),
        path="/mcp",
    )


if __name__ == "__main__":
    main()
