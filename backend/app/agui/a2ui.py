"""A2UI — Agent-to-UI generative widget specification.

Based on the AG-UI protocol's A2UI concept from NTT_Data_Hackathon_27.
Agents emit structured UI component specs via STATE_DELTA events.
The frontend renders them as live-updating widgets alongside the chat.

Widget types (AG-UI reference style):
  metric_card     : KPI / stat card with value, label, trend
  task_list       : Live todo/task tracker with status icons
  data_table      : Tabular data with headers + rows
  code_block      : Syntax-highlighted code with execution result
  approval_card   : HITL approval widget with actions
  progress_steps  : Step-by-step progress tracker (AML pipeline stages)
  insight_card    : Summary insight with icon and category
  agent_status    : Multi-agent execution status panel
  text_block      : Plain text / markdown paragraph
  error_card      : Error display with details
  widget_panel    : Container with layout options
"""
from __future__ import annotations

from typing import Any, Optional


# ---------------------------------------------------------------------------
# Widget builders
# ---------------------------------------------------------------------------

def metric_card(
    label: str,
    value: Any,
    unit: Optional[str] = None,
    trend: Optional[str] = None,         # up | down | neutral
    trend_value: Optional[str] = None,
    icon: Optional[str] = None,
    color: str = "blue",                  # blue | green | red | amber | purple
) -> dict:
    """KPI / stat card — renders a single metric with optional trend indicator."""
    return {
        "component": "metric_card",
        "props": {
            "label": label,
            "value": str(value),
            "unit": unit,
            "trend": trend,
            "trend_value": trend_value,
            "icon": icon,
            "color": color,
        },
    }


def task_list(
    title: str,
    tasks: list[dict],   # [{id, label, status: pending|running|done|error, detail?}]
    show_progress: bool = True,
) -> dict:
    """Live task/todo tracker — shows plan steps with status badges."""
    return {
        "component": "task_list",
        "props": {
            "title": title,
            "tasks": tasks,
            "show_progress": show_progress,
        },
    }


def data_table(
    title: str,
    headers: list[str],
    rows: list[list[Any]],
    caption: Optional[str] = None,
    highlight_last_row: bool = False,
) -> dict:
    """Tabular data widget — renders a styled table with headers and rows."""
    return {
        "component": "data_table",
        "props": {
            "title": title,
            "headers": headers,
            "rows": rows,
            "caption": caption,
            "highlight_last_row": highlight_last_row,
        },
    }


def code_block(
    language: str,
    code: str,
    filename: Optional[str] = None,
    stdout: Optional[str] = None,
    stderr: Optional[str] = None,
    exit_code: Optional[int] = None,
    execution_time_ms: Optional[int] = None,
) -> dict:
    """Code + execution result widget."""
    return {
        "component": "code_block",
        "props": {
            "language": language,
            "code": code,
            "filename": filename,
            "stdout": stdout,
            "stderr": stderr,
            "exit_code": exit_code,
            "execution_time_ms": execution_time_ms,
        },
    }


def approval_card(
    approval_id: str,
    title: str,
    description: str,
    details: dict,
    actions: Optional[list[str]] = None,
    severity: str = "warning",   # info | warning | danger
) -> dict:
    """HITL approval widget — prominent card with approve/reject/edit actions."""
    return {
        "component": "approval_card",
        "props": {
            "approval_id": approval_id,
            "title": title,
            "description": description,
            "details": details,
            "actions": actions or ["approve", "reject", "edit"],
            "severity": severity,
        },
    }


def progress_steps(
    title: str,
    steps: list[dict],   # [{label, status: pending|active|done|error, detail?}]
    current_step: int = 0,
) -> dict:
    """Step-by-step progress tracker — ideal for AML pipeline stages."""
    return {
        "component": "progress_steps",
        "props": {
            "title": title,
            "steps": steps,
            "current_step": current_step,
        },
    }


def insight_card(
    title: str,
    content: str,
    category: str = "info",   # info | success | warning | analysis | research | code | aml
    icon: Optional[str] = None,
    source_agent: Optional[str] = None,
    confidence: Optional[float] = None,
) -> dict:
    """Insight card — displays a finding/conclusion from an agent."""
    return {
        "component": "insight_card",
        "props": {
            "title": title,
            "content": content,
            "category": category,
            "icon": icon,
            "source_agent": source_agent,
            "confidence": confidence,
        },
    }


def agent_status(
    agents: list[dict],   # [{name, role, status: idle|running|done|error, result_summary?}]
    title: str = "Agent Execution",
) -> dict:
    """Multi-agent execution status panel."""
    return {
        "component": "agent_status",
        "props": {
            "title": title,
            "agents": agents,
        },
    }


def text_block(content: str, variant: str = "normal") -> dict:
    """variant: normal | info | warning | success | muted"""
    return {
        "component": "text",
        "props": {"content": content, "variant": variant},
    }


def error_card(title: str, message: str, detail: Optional[str] = None) -> dict:
    return {
        "component": "error_card",
        "props": {"title": title, "message": message, "detail": detail},
    }


def widget_panel(widgets: list[dict], layout: str = "stack") -> dict:
    """layout: stack | grid | tabs"""
    return {
        "component": "widget_panel",
        "props": {
            "layout": layout,
            "widgets": widgets,
        },
    }


# ---------------------------------------------------------------------------
# AML-specific widget helpers
# ---------------------------------------------------------------------------

def aml_stage_card(stage: str, status: str, detail: str = "") -> dict:
    """AML pipeline stage progress card — rendered as a progress_steps item."""
    return {
        "type": "aml_stage_card",
        "stage": stage,
        "status": status,
        "detail": detail,
    }


def aml_pipeline_progress(stages: list[dict]) -> dict:
    """Full AML pipeline progress widget showing all 8 stages."""
    return progress_steps(
        title="AML Investigation Pipeline",
        steps=[
            {
                "label": s.get("stage", ""),
                "status": s.get("status", "pending"),
                "detail": s.get("detail", ""),
            }
            for s in stages
        ],
    )


def aml_findings_table(observations: list[dict]) -> dict:
    """Render AML investigation findings as a data table."""
    rows = []
    for obs in observations:
        if isinstance(obs, dict):
            finding = obs.get("finding", str(obs))
            evidence = ", ".join(obs.get("evidence_ids", []))
            rows.append([finding, evidence])
        else:
            rows.append([str(obs), ""])
    return data_table(
        title="Investigation Findings",
        headers=["Finding", "Evidence IDs"],
        rows=rows,
    )


# ---------------------------------------------------------------------------
# Demo / convenience widget sets (used by responder node)
# ---------------------------------------------------------------------------

def demo_research_widgets(query: str) -> list[dict]:
    """Example: Research agent widget output for AG-UI demo."""
    return [
        progress_steps(
            title="Research Pipeline",
            steps=[
                {"label": "Query Analysis", "status": "done", "detail": f'Parsed: "{query}"'},
                {"label": "Knowledge Retrieval", "status": "done"},
                {"label": "Synthesis", "status": "done"},
                {"label": "Confidence Check", "status": "done"},
            ],
            current_step=4,
        ),
        insight_card(
            title="Research Finding",
            content=f'The query "{query}" was processed by the research agent.',
            category="research",
            source_agent="researcher",
            confidence=0.82,
        ),
    ]


def demo_calculation_widgets(expression: str, result: str) -> list[dict]:
    """Example: Calculator/code agent widget output."""
    return [
        code_block(
            language="python",
            code=f"result = {expression}\nprint(result)",
            stdout=result,
            exit_code=0,
            execution_time_ms=12,
        ),
        metric_card(
            label="Calculation Result",
            value=result,
            icon="🔢",
            color="green",
        ),
    ]


def demo_agent_execution_widgets(plan: list[str]) -> list[dict]:
    """Example: Multi-agent status panel."""
    return [
        agent_status(
            title="Multi-Agent Execution",
            agents=[
                {"name": "Planner", "role": "planner", "status": "done",
                 "result_summary": f"{len(plan)} tasks planned"},
                {"name": "Researcher", "role": "researcher", "status": "done",
                 "result_summary": "Research completed"},
                {"name": "Reviewer", "role": "reviewer", "status": "done",
                 "result_summary": "Passed diligence check"},
            ],
        ),
        task_list(
            title="Execution Plan",
            tasks=[
                {"id": str(i + 1), "label": task, "status": "done"}
                for i, task in enumerate(plan)
            ] if plan else [
                {"id": "1", "label": "Analyze request", "status": "done"},
                {"id": "2", "label": "Research & gather data", "status": "done"},
                {"id": "3", "label": "Synthesize response", "status": "done"},
            ],
        ),
    ]
