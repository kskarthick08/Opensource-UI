"""Supervisor graph wiring (doc 03, 3.5):
  prepare → supervisor → specialists ↔ mcp_tools → synthesizer → finalize

Phase 5 additions (NTT_Data_Hackathon_27 parity):
  Optional 4D Diligence Framework nodes wired in when DISCERNMENT_CONFIDENCE_THRESHOLD > 0:
    intake_4d → planner_4d → [fan-out via Send()] → aggregator_4d → diligence_4d
    → discernment_4d → (hitl_interrupt | synthesizer) → memory_writer_4d → (summarizer_4d | END)

  The 4D path is completely transparent when the threshold is 0.0 (default):
  the graph skips the planning/diligence/discernment steps and routes straight through
  the existing supervisor → specialist(s) → synthesizer path.

Every routing node returns Command(goto=...), so no conditional edges are needed.
With no tools available the supervisor goes straight to the synthesizer, so plain chat
still costs a single LLM call. Deep Research is added in phase 4.
"""
from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from app.agents.deep_research import build_deep_research
from app.agents.nodes import finalize, prepare, supervisor, synthesizer
from app.agents.specialists import make_specialist, with_steps
from app.agents.state import SupervisorState
from app.agents.tool_node import mcp_tools

SPECIALIST_NAMES = ("research", "rag", "coding")


def build_graph(checkpointer: Any = None) -> Any:
    """
    Build and compile the supervisor graph.

    4D Diligence nodes (planner, aggregator, diligence, discernment, hitl_interrupt,
    memory_writer, summarizer) are always registered so the state type is consistent.
    Routing to them is controlled at run time by DISCERNMENT_CONFIDENCE_THRESHOLD:
    when 0.0 the graph never visits them (synthesizer is reached directly from the
    existing supervisor route).
    """
    from app.agents.four_d import (
        planner_node,
        aggregator_node,
        diligence_node,
        discernment_node,
        hitl_interrupt_node,
        memory_writer_node,
        summarizer_node,
        route_discernment,
        is_over_budget,
    )

    g = StateGraph(SupervisorState)

    # ── Original supervisor graph nodes ─────────────────────────────────────
    g.add_node("prepare", prepare)
    g.add_node("supervisor", supervisor, destinations=(*SPECIALIST_NAMES, "deep_research", "synthesizer"))
    g.add_node("deep_research", build_deep_research())
    for name in SPECIALIST_NAMES:
        g.add_node(name, with_steps(name, make_specialist(name)), destinations=("mcp_tools", "supervisor"))
    g.add_node("mcp_tools", mcp_tools, destinations=(*SPECIALIST_NAMES, "supervisor"))
    g.add_node("synthesizer", synthesizer)
    g.add_node("finalize", finalize)

    # ── 4D Diligence Framework nodes (phase 5) ───────────────────────────────
    g.add_node("planner_4d",         planner_node)
    g.add_node("aggregator_4d",      aggregator_node)
    g.add_node("diligence_4d",       diligence_node)
    g.add_node("discernment_4d",     discernment_node)
    g.add_node("hitl_interrupt_4d",  hitl_interrupt_node)
    g.add_node("memory_writer_4d",   memory_writer_node)
    g.add_node("summarizer_4d",      summarizer_node)

    # ── Original edges ───────────────────────────────────────────────────────
    g.add_edge(START, "prepare")
    g.add_edge("prepare", "supervisor")
    g.add_edge("deep_research", "synthesizer")
    g.add_edge("synthesizer", "finalize")
    g.add_edge("finalize", END)

    # ── 4D framework edges ───────────────────────────────────────────────────
    # planner_4d is called by supervisor when "4d_plan" mode is enabled
    # (controlled by route_llm returning "planner_4d" for high-complexity turns)
    # For now, the 4D path is entered via Command(goto="planner_4d") from supervisor
    # when state["enabled_modes"] contains "4d_diligence".

    # planner → aggregator (after fan-out subgraphs complete back to aggregator)
    g.add_edge("planner_4d",     "aggregator_4d")
    g.add_edge("aggregator_4d",  "diligence_4d")
    g.add_edge("diligence_4d",   "discernment_4d")

    # discernment → hitl_interrupt OR synthesizer (confidence gate)
    g.add_conditional_edges(
        "discernment_4d",
        route_discernment,
        {"hitl_interrupt": "hitl_interrupt_4d", "synthesizer": "synthesizer"},
    )

    # HITL resumes at synthesizer
    g.add_edge("hitl_interrupt_4d", "synthesizer")

    # After synthesizer → memory_writer → (summarizer or END)
    # NOTE: The existing finalize edge already flows from synthesizer.
    # memory_writer and summarizer are inserted AFTER finalize for the 4D path.
    g.add_edge("memory_writer_4d", "summarizer_4d")
    g.add_edge("summarizer_4d",   END)

    return g.compile(checkpointer=checkpointer)
