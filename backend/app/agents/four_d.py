"""4D Diligence Framework — Delegation, Diligence, Discernment, Decision.

Mirrors NTT_Data_Hackathon_27/backend/app/graph/builder.py's 4D framework
but implemented as bolt-on nodes that integrate with MOA's existing
supervisor graph architecture.

The 4D Framework adds 4 new optional nodes to the graph:
  - planner_node       : Delegation — LLM plans and delegates to sub-agents
  - aggregator_node    : aggregates parallel sub-agent results
  - diligence_node     : Diligence — reviewer LLM validates outputs against plan
  - discernment_node   : Discernment — confidence scoring + HITL gate
  - memory_writer_node : persists turn results to LangGraph Store
  - summarizer_node    : rolling context summarization when over budget

These are exposed as standalone functions that can be wired into the
existing StateGraph in backend/app/agents/graph.py.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.tools import tool
from langchain_core.runnables import RunnableConfig
from langgraph.types import Command, interrupt

from app.agents.context import get_ctx
from app.agents.emit import emit
from app.agents.state import SupervisorState

log = logging.getLogger("moa.4d")

# ---------------------------------------------------------------------------
# Agent registry — sub-agents available for fan-out
# ---------------------------------------------------------------------------

AGENT_REGISTRY = {
    "researcher": "Answers factual questions, searches the web, summarises.",
    "coder":      "Writes and runs Python code, produces files and artifacts.",
    "tool_user":  "Uses registered MCP tools and external APIs.",
}


def get_agent_descriptions() -> str:
    return "\n".join(f"  - {name}: {desc}" for name, desc in AGENT_REGISTRY.items())


def resolve_agent_name(instructions: str) -> str:
    """Heuristic: pick an agent name based on instruction keywords."""
    low = instructions.lower()
    if any(w in low for w in ("code", "run", "compute", "calculate", "python", "script")):
        return "coder"
    if any(w in low for w in ("tool", "api", "mcp", "fetch", "call")):
        return "tool_user"
    return "researcher"


# ---------------------------------------------------------------------------
# Planner tools (called by planner LLM)
# ---------------------------------------------------------------------------

@tool
def write_todos(tasks: list[str]) -> str:
    """Record the plan as a list of tasks. Call this FIRST to externalize the plan."""
    return f"Plan recorded: {len(tasks)} tasks."


@tool
def task(agent_name: str, instructions: str) -> str:
    """Delegate a task to a sub-agent. Valid agent_names: researcher, coder, tool_user."""
    return f"Task delegated to {agent_name}: {instructions[:200]}"


PLANNER_TOOLS = [write_todos, task]


# ---------------------------------------------------------------------------
# Node: planner (Delegation)
# ---------------------------------------------------------------------------

async def planner_node(state: SupervisorState, config: RunnableConfig) -> dict[str, Any]:
    """
    Deep-Agent planner: calls write_todos + task() to build a plan and delegate.
    Falls back to a single researcher task if LLM does not cooperate.
    """
    ctx = get_ctx(config)
    await emit("agent_step", {"id": "planner-0", "agent": "planner", "kind": "plan",
                               "label": "Planning tasks", "status": "running"}, config)

    from app.graph.store import read_long_term_memory, format_ltm_for_prompt
    from app.api.providers import get_system_prompt

    user_id = state.get("user_id", "")
    ltm: dict = {}
    if user_id:
        try:
            async with ctx.pool.connection() as conn:
                ltm = await read_long_term_memory(conn, user_id)
        except Exception:
            pass

    agent_descriptions = get_agent_descriptions()
    ltc_text = format_ltm_for_prompt(ltm)

    try:
        async with ctx.pool.connection() as conn:
            system_prompt = await get_system_prompt(conn, "planner", {
                "agent_descriptions": agent_descriptions,
                "long_term_context": ltc_text,
            })
    except Exception:
        system_prompt = (
            f"You are a planning agent. Break the user request into sub-tasks and delegate. "
            f"Available agents:\n{agent_descriptions}\nCall write_todos() first, then task() for each."
        )

    llm = ctx.llm_factory("agent", dict(state))
    llm_with_tools = llm.bind_tools(PLANNER_TOOLS)

    messages = [SystemMessage(content=system_prompt)] + list(state.get("messages", []))
    response = await llm_with_tools.ainvoke(messages, config=config)

    plan: list[str] = []
    next_agents: list[str] = []
    agent_tasks: dict[str, str] = {}

    if hasattr(response, "tool_calls") and response.tool_calls:
        for tc in response.tool_calls:
            if tc["name"] == "write_todos":
                plan.extend(tc["args"].get("tasks", []))
            elif tc["name"] == "task":
                agent_name = tc["args"].get("agent_name", "researcher")
                instructions = tc["args"].get("instructions", "")
                if agent_name not in AGENT_REGISTRY:
                    agent_name = resolve_agent_name(instructions)
                next_agents.append(agent_name)
                agent_tasks[agent_name] = instructions

    # Fallback: single researcher task from last user message
    if not plan:
        last_human = next(
            (m for m in reversed(state.get("messages", [])) if isinstance(m, HumanMessage)), None
        )
        content = last_human.content if last_human else "Help the user."
        plan = [content]
        next_agents = ["researcher"]
        agent_tasks["researcher"] = content if isinstance(content, str) else str(content)

    done = {"id": "planner-0", "agent": "planner", "kind": "plan",
            "label": f"Plan: {len(plan)} tasks", "status": "done", "detail": plan}
    await emit("agent_step", done, config)

    return {
        "messages": [response],
        "plan": plan,
        "next_agents": next_agents,
        "execution_context": {"agent_tasks": agent_tasks},
        "sub_results": {},
        "agent_steps": [done],
    }


# ---------------------------------------------------------------------------
# Node: aggregator
# ---------------------------------------------------------------------------

async def aggregator_node(state: SupervisorState, config: RunnableConfig) -> dict[str, Any]:
    """Collect and log parallel sub-agent results."""
    sub_results = state.get("sub_results") or {}
    log.info("4d_aggregator agents=%s", list(sub_results.keys()))
    await emit("agent_step", {"id": "aggregator-0", "agent": "supervisor", "kind": "route",
                               "label": f"Aggregated {len(sub_results)} agent results",
                               "status": "done"}, config)
    return {}


# ---------------------------------------------------------------------------
# Node: diligence (Diligence)
# ---------------------------------------------------------------------------

async def diligence_node(state: SupervisorState, config: RunnableConfig) -> dict[str, Any]:
    """
    Reviewer LLM: checks whether sub-agent outputs address the declared plan.
    Returns a diligence result with passed/issues.
    """
    ctx = get_ctx(config)
    from app.api.providers import get_system_prompt

    plan_text = "\n".join(state.get("plan") or [])
    results_text = json.dumps(state.get("sub_results") or {}, default=str)[:2000]

    try:
        async with ctx.pool.connection() as conn:
            system_prompt = await get_system_prompt(conn, "reviewer", {
                "plan": plan_text,
                "sub_results": results_text,
            })
    except Exception:
        system_prompt = (
            f"You are a diligence reviewer. Check if the results address the plan.\n"
            f"Plan:\n{plan_text}\n\nResults:\n{results_text}\n\n"
            f'Output JSON: {{"passed": bool, "issues": [str]}}.'
        )

    await emit("agent_step", {"id": "diligence-0", "agent": "supervisor", "kind": "plan",
                               "label": "Running diligence check", "status": "running"}, config)

    llm = ctx.llm_factory("agent", dict(state))
    response = await llm.ainvoke(system_prompt, config=config)
    content = response.content if hasattr(response, "content") else str(response)

    parsed = _parse_json_response(content)
    passed = parsed.get("passed", True)
    issues = parsed.get("issues", [])

    if not passed:
        log.warning("4d_diligence_failed issues=%s", issues)

    done = {"id": "diligence-0", "agent": "supervisor", "kind": "plan",
            "label": f"Diligence: {'passed' if passed else 'issues found'}", "status": "done",
            "detail": {"passed": passed, "issues": issues}}
    await emit("agent_step", done, config)

    return {
        "messages": [AIMessage(content=f"[Diligence] {content}")],
        "execution_context": {**(state.get("execution_context") or {}), "diligence_result": parsed},
        "agent_steps": [done],
    }


# ---------------------------------------------------------------------------
# Node: discernment (Discernment + confidence gate)
# ---------------------------------------------------------------------------

async def discernment_node(state: SupervisorState, config: RunnableConfig) -> dict[str, Any]:
    """
    Confidence-scoring LLM: scores 0.0–1.0 and decides HITL or auto-respond.
    Sets discernment_score and discernment_needs_human in state.
    """
    ctx = get_ctx(config)
    from app.api.providers import get_system_prompt

    results_text = json.dumps(state.get("sub_results") or {}, default=str)[:2000]

    try:
        async with ctx.pool.connection() as conn:
            system_prompt = await get_system_prompt(conn, "critic", {
                "sub_results": results_text,
            })
    except Exception:
        system_prompt = (
            f"You are a discernment critic. Score your confidence (0.0–1.0) in the results.\n"
            f"Sub-results:\n{results_text}\n\n"
            f'Output JSON: {{"confidence": float, "needs_human": bool, "reason": str}}.'
        )

    await emit("agent_step", {"id": "discernment-0", "agent": "supervisor", "kind": "plan",
                               "label": "Running discernment check", "status": "running"}, config)

    llm = ctx.llm_factory("agent", dict(state))
    response = await llm.ainvoke(system_prompt, config=config)
    content = response.content if hasattr(response, "content") else str(response)

    parsed = _parse_json_response(content)
    confidence = float(parsed.get("confidence", 1.0))
    needs_human = bool(parsed.get("needs_human", False))

    done = {"id": "discernment-0", "agent": "supervisor", "kind": "plan",
            "label": f"Discernment score: {confidence:.2f}", "status": "done",
            "detail": {"confidence": confidence, "needs_human": needs_human}}
    await emit("agent_step", done, config)

    return {
        "discernment_score": confidence,
        "discernment_needs_human": needs_human,
        "execution_context": {**(state.get("execution_context") or {}), "discernment_result": parsed},
        "agent_steps": [done],
    }


def route_discernment(state: SupervisorState) -> str:
    """Route to HITL or synthesizer based on discernment score."""
    from app.core.config import get_settings
    threshold = get_settings().discernment_confidence_threshold
    # threshold == 0.0 means HITL is completely disabled
    if threshold <= 0.0:
        return "synthesizer"
    score = state.get("discernment_score", 1.0)
    if score < threshold:
        return "hitl_interrupt"
    return "synthesizer"


# ---------------------------------------------------------------------------
# Node: HITL interrupt (graph-level pause)
# ---------------------------------------------------------------------------

async def hitl_interrupt_node(state: SupervisorState, config: RunnableConfig) -> dict[str, Any]:
    """
    Pause graph execution for human approval.
    Resumed via POST /messages/{id}/resume with the decision payload.
    """
    exec_ctx = state.get("execution_context") or {}
    discernment = exec_ctx.get("discernment_result", {})

    approval_payload = {
        "type": "approval_request",
        "node_name": "hitl_interrupt",
        "plan": state.get("plan", []),
        "sub_results_summary": {
            k: str(v)[:300] for k, v in (state.get("sub_results") or {}).items()
        },
        "discernment_score": state.get("discernment_score", 0.0),
        "discernment_reason": discernment.get("reason", ""),
    }

    await emit("agent_step", {"id": "hitl-0", "agent": "supervisor", "kind": "route",
                               "label": "Awaiting human approval", "status": "running"}, config)

    # LangGraph interrupt() — graph pauses here until resumed
    decision = interrupt({
        "type": "approval_request",
        "payload": approval_payload,
    })

    return {
        "pending_approval": {"decision": decision, "payload": approval_payload},
        "execution_context": {**(state.get("execution_context") or {}), "hitl_decision": decision},
    }


# ---------------------------------------------------------------------------
# Node: memory_writer
# ---------------------------------------------------------------------------

async def memory_writer_node(state: SupervisorState, config: RunnableConfig) -> dict[str, Any]:
    """Persist turn results to LangGraph Store for long-term memory."""
    ctx = get_ctx(config)
    user_id = state.get("user_id", "")
    thread_id = state.get("thread_id", "")

    if not user_id:
        return {}

    sub_results = state.get("sub_results") or {}
    if sub_results:
        try:
            from app.graph.store import write_long_term_memory
            async with ctx.pool.connection() as conn:
                await write_long_term_memory(
                    conn, user_id,
                    category="facts",
                    key=f"turn_{thread_id}",
                    value={"results_summary": {k: str(v)[:500] for k, v in sub_results.items()}},
                )
        except Exception as exc:
            log.warning("memory_writer_failed", extra={"error": str(exc)[:200]})

    return {}


# ---------------------------------------------------------------------------
# Rolling context summarization
# ---------------------------------------------------------------------------

TOKEN_BUDGET = 8000  # rough character estimate (1 token ≈ 4 chars)


def estimate_tokens(messages: list) -> int:
    """Rough token estimate: total characters / 4."""
    total = 0
    for m in messages:
        content = getattr(m, "content", "")
        if isinstance(content, str):
            total += len(content)
        elif isinstance(content, list):
            total += sum(len(str(b)) for b in content)
    return total // 4


def is_over_budget(messages: list, budget: int = TOKEN_BUDGET) -> bool:
    return estimate_tokens(messages) > budget


async def summarizer_node(state: SupervisorState, config: RunnableConfig) -> dict[str, Any]:
    """
    Rolling context summarization: when the conversation exceeds TOKEN_BUDGET,
    summarize older messages and replace them with a single summary message.
    """
    ctx = get_ctx(config)
    messages = list(state.get("messages", []))
    if not is_over_budget(messages):
        return {}

    # Keep the last 4 messages verbatim; summarize the rest
    to_summarize = messages[:-4] if len(messages) > 4 else []
    keep = messages[-4:] if len(messages) > 4 else messages

    if not to_summarize:
        return {}

    conversation_text = "\n".join(
        f"{getattr(m, 'type', type(m).__name__)}: {str(getattr(m, 'content', ''))[:500]}"
        for m in to_summarize
    )
    prompt = (
        f"Summarize the following conversation history concisely, preserving key facts "
        f"and decisions. Output only the summary, no preamble.\n\n{conversation_text}"
    )

    try:
        llm = ctx.llm_factory("agent", dict(state))
        response = await llm.ainvoke(prompt, config=config)
        summary_content = response.content if hasattr(response, "content") else str(response)
        summary_msg = SystemMessage(content=f"[Conversation summary]: {summary_content}")
        return {"messages": [summary_msg] + keep}
    except Exception as exc:
        log.warning("summarizer_failed", extra={"error": str(exc)[:200]})
        return {}


# ---------------------------------------------------------------------------
# JSON response parser (shared by diligence and discernment)
# ---------------------------------------------------------------------------

def _parse_json_response(text: str) -> dict:
    """Extract the first JSON object from an LLM response string."""
    if not text:
        return {}
    # Try direct parse
    try:
        return json.loads(text.strip())
    except (json.JSONDecodeError, TypeError):
        pass
    # Try extracting from code fences or inline
    for pat in [r"```(?:json)?\s*(\{.*?\})\s*```", r"\{.*\}"]:
        m = re.search(pat, text, re.DOTALL)
        if m:
            candidate = m.group(1) if "```" in pat else m.group(0)
            try:
                return json.loads(candidate)
            except json.JSONDecodeError:
                pass
    return {}
