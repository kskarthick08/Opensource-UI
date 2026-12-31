"""Disconnected in-memory approval experiment; not an authorization boundary.

This graph does not execute tools. Its checkpointer is supplied by the caller,
and durable storage, ownership checks, expiry, replay protection, and any API
integration remain separate requirements.
"""

from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt


class ApprovalState(TypedDict):
    prompt: str
    decision: Literal["allow", "deny"]


def request_decision(state: ApprovalState) -> dict:
    prompt = state["prompt"]
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 500:
        raise ValueError("Invalid approval prompt")
    decision = interrupt({"kind": "approval", "prompt": prompt, "options": ["allow", "deny"]})
    if decision not in ("allow", "deny") or not isinstance(decision, str):
        raise ValueError("Invalid approval decision")
    return {"decision": decision}


def build_approval_prototype(checkpointer):
    """Compile an experiment; callers must not use it to authorize side effects."""
    builder = StateGraph(ApprovalState)
    builder.add_node("request_decision", request_decision)
    builder.add_edge(START, "request_decision")
    builder.add_edge("request_decision", END)
    return builder.compile(checkpointer=checkpointer)
