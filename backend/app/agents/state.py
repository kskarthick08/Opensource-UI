"""Agent state (doc 03, 3.4). Must stay JSON-serializable for checkpointing.

Non-serializable dependencies (toolset, citation registry, DB factories) travel in
config["configurable"]["ctx"], never in state.

Phase 5 additions (NTT_Data_Hackathon_27 parity):
  - 4D Diligence Framework fields: next_agents, execution_context, sub_results,
    discernment_score, discernment_needs_human, pending_approval
  - A2UI responder fields: final_response, ui_blocks
  - Long-term context: long_term_context
"""
from __future__ import annotations

import operator
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages

AgentName = Literal["research", "rag", "coding", "synthesizer"]


# ---------------------------------------------------------------------------
# Custom reducers — must be defined BEFORE the TypedDict that references them
# ---------------------------------------------------------------------------

def _merge_dicts(a: dict | None, b: dict | None) -> dict:
    """
    Reducer for sub_results: merge parallel sub-agent outputs.
    Later keys overwrite earlier ones (last-writer wins per agent name).
    """
    merged = dict(a or {})
    merged.update(b or {})
    return merged


# ---------------------------------------------------------------------------
# Main agent state
# ---------------------------------------------------------------------------

class SupervisorState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]  # rebuilt from the DB path each run

    # run context, set once by `prepare`
    user_id: str
    thread_id: str
    assistant_message_id: str
    model: str
    persona: dict[str, Any] | None
    collection_ids: list[str]
    is_temporary: bool
    memories: list[str]
    enabled_modes: list[str]
    run_params: dict[str, Any]  # JSON-safe parameters a resume needs (model, sampling, tools, collections)
    available_agents: list[AgentName]

    # routing
    route: str | None
    active_agent: str | None
    handoffs: int
    deep_research: bool

    # accumulated outputs (reducers make parallel branches safe)
    evidence: Annotated[list[dict[str, Any]], operator.add]
    citations: Annotated[list[dict[str, Any]], operator.add]
    artifacts: Annotated[list[dict[str, Any]], operator.add]
    agent_steps: Annotated[list[dict[str, Any]], operator.add]

    # research scratch (used from phase 3 and 4)
    plan: list[str]
    sub_query: str   # one fan-out branch of Deep Research (passed through Send)
    research_round: int
    gaps: list[str]

    # ── 4D Diligence Framework fields (phase 5 — NTT_Data_Hackathon_27 parity) ──

    # Delegation (planner node)
    next_agents: list[str]              # sub-agents chosen by the planner
    execution_context: dict[str, Any]   # agent_tasks, diligence_result, discernment_result, hitl_decision

    # Aggregation (parallel sub-agent results, merged by _merge_dicts)
    sub_results: Annotated[dict[str, Any], _merge_dicts]

    # Discernment gate
    discernment_score: float            # 0.0–1.0 confidence score from the critic LLM
    discernment_needs_human: bool       # explicit flag from the critic

    # HITL interrupt
    pending_approval: dict[str, Any] | None   # populated when the graph pauses for human review

    # Responder / A2UI
    final_response: str                 # composed answer text (from responder node)
    ui_blocks: Annotated[list[dict[str, Any]], operator.add]  # A2UI generative widget specs

    # Long-term context (loaded by intake / memory_writer nodes via LangGraph Store)
    long_term_context: dict[str, Any]


# ---------------------------------------------------------------------------
# Factory helper
# ---------------------------------------------------------------------------

def initial_state(**kw: Any) -> dict[str, Any]:
    """Return a fully-initialised SupervisorState dict suitable for graph invocation."""
    base: dict[str, Any] = {
        "collection_ids": [],
        "is_temporary": False,
        "memories": [],
        "enabled_modes": [],
        "run_params": {},
        "available_agents": [],
        "route": None,
        "active_agent": None,
        "handoffs": 0,
        "deep_research": False,
        "evidence": [],
        "citations": [],
        "artifacts": [],
        "agent_steps": [],
        "plan": [],
        "research_round": 0,
        "gaps": [],
        # 4D fields
        "next_agents": [],
        "execution_context": {},
        "sub_results": {},
        "discernment_score": 1.0,
        "discernment_needs_human": False,
        "pending_approval": None,
        "final_response": "",
        "ui_blocks": [],
        "long_term_context": {},
    }
    base.update(kw)
    return base
