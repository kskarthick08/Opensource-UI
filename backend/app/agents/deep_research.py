"""Deep Research subgraph (doc 03, 3.7): plan -> parallel gather -> read -> reflect, bounded by hard budgets.

It calls MCP tools directly and deterministically (no tool-calling LLM per sub-query), so it also works on models
without native tool calling. Every LLM step has a fallback, so a bad structured output never fails the run.
"""
from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send
from pydantic import BaseModel, Field

from app.agents.context import get_ctx
from app.agents.emit import emit
from app.agents.nodes import render_evidence, user_visible_history
from app.agents.state import SupervisorState
from app.agents.tool_node import execute_call

MAX_ROUNDS = 3
MAX_QUERIES = 6
MAX_URLS = 8
WALL_CLOCK_S = 240
PAGE_CHARS = 6000
SEARCH, READ, RAG = "web_search__web_search", "web_search__read_url", "rag__rag_search"

PLAN_PROMPT = "Break the user's question into 3-6 focused web search queries that together cover it. Queries only."
REFLECT_PROMPT = ("Given the question and the evidence so far, is it sufficient to write a thorough, cited answer? "
                  "If not, list up to 4 specific gaps to research next.")


class Plan(BaseModel):
    sub_queries: list[str] = Field(min_length=1, max_length=MAX_QUERIES)


class Reflection(BaseModel):
    sufficient: bool
    gaps: list[str] = Field(default_factory=list, max_length=4)


def question_of(state: SupervisorState) -> str:
    for m in reversed(state.get("messages", [])):
        if isinstance(m, HumanMessage):
            return m.content if isinstance(m.content, str) else str(m.content)
    return ""


def deadline_of(ctx: Any) -> float:
    return ctx.extras.setdefault("dr_deadline", time.monotonic() + WALL_CLOCK_S)


def out_of_budget(ctx: Any) -> bool:
    return time.monotonic() >= deadline_of(ctx)


def checkpoint(ctx: Any) -> None:
    """Stop takes effect between steps."""
    if ctx.cancel.is_set():
        raise asyncio.CancelledError


def tool_names(ctx: Any) -> set[str]:
    return {t.name for t in ctx.toolset.tools} if ctx.toolset else set()


async def step(config: RunnableConfig, sid: str, label: str, status: str, detail: Any = None) -> dict[str, Any]:
    payload = {"id": sid, "agent": "research", "kind": "tool" if sid.startswith(("gather", "read")) else "plan",
               "label": label, "status": status, **({"detail": detail} if detail is not None else {})}
    await emit("agent_step", payload, config)
    return payload


def call(name: str, args: dict[str, Any]) -> dict[str, Any]:
    return {"id": f"dr-{uuid.uuid4().hex[:12]}", "name": name, "args": args}


async def plan(state: SupervisorState, config: RunnableConfig) -> dict[str, Any]:
    ctx = get_ctx(config)
    checkpoint(ctx)
    deadline_of(ctx)  # starts the wall clock
    await step(config, "plan-0", "Planning research", "running")
    question = question_of(state)
    try:
        out = await ctx.llm_factory("agent", dict(state)).with_structured_output(Plan).ainvoke(
            [SystemMessage(PLAN_PROMPT), HumanMessage(question)], config=config)
        queries = [q.strip() for q in (out if isinstance(out, Plan) else Plan.model_validate(out)).sub_queries if q.strip()]
    except Exception:  # noqa: BLE001 - fall back to the question itself, never fail the run
        queries = []
    queries = (queries or [question])[:MAX_QUERIES]
    done = await step(config, "plan-0", "Planning research", "done", queries)
    return {"plan": queries, "research_round": 0, "agent_steps": [done]}


def fan_out(state: SupervisorState) -> list[Send]:
    return [Send("gather_one", {**state, "sub_query": q}) for q in (state.get("plan") or [])[:MAX_QUERIES]]


async def gather_one(state: SupervisorState, config: RunnableConfig) -> dict[str, Any]:
    ctx = get_ctx(config)
    checkpoint(ctx)
    q = state["sub_query"]  # type: ignore[typeddict-item]
    names = tool_names(ctx)
    calls = [call(SEARCH, {"query": q, "max_results": 5})] if SEARCH in names else []
    if state.get("collection_ids") and RAG in names:
        calls.append(call(RAG, {"query": q, "top_k": 6}))
    if not calls or out_of_budget(ctx):
        return {}
    results = await asyncio.gather(*(execute_call(ctx, c, "research", state["assistant_message_id"], config)
                                     for c in calls))
    return {"evidence": [{"agent": "research", "query": q, "text": r.text, "urls": r.urls} for r in results if r.ok],
            "citations": [c for r in results for c in r.cites]}


async def read(state: SupervisorState, config: RunnableConfig) -> dict[str, Any]:
    ctx = get_ctx(config)
    checkpoint(ctx)
    seen: set[str] = ctx.extras.setdefault("read_urls", set())
    urls: list[str] = []
    for item in state.get("evidence", []):
        for u in item.get("urls", []):
            if u not in seen and u not in urls and len(urls) < MAX_URLS:
                urls.append(u)
    if not urls or READ not in tool_names(ctx) or out_of_budget(ctx):
        return {}
    seen.update(urls)
    await step(config, f"read-{state.get('research_round', 0)}", f"Reading {len(urls)} pages", "running")
    sem = asyncio.Semaphore(4)

    async def one(u: str) -> Any:
        async with sem:
            return await execute_call(ctx, call(READ, {"url": u}), "research", state["assistant_message_id"], config)

    pages = await asyncio.gather(*(one(u) for u in urls))
    done = await step(config, f"read-{state.get('research_round', 0)}", f"Read {len(urls)} pages", "done")
    return {"evidence": [{"agent": "research", "text": p.text[:PAGE_CHARS], "urls": []} for p in pages if p.ok],
            "citations": [c for p in pages for c in p.cites], "agent_steps": [done]}


async def reflect(state: SupervisorState, config: RunnableConfig) -> dict[str, Any]:
    """Decide whether another round is needed. Budgets are enforced here, in code, not by the model."""
    ctx = get_ctx(config)
    checkpoint(ctx)
    if state.get("research_round", 0) + 1 >= MAX_ROUNDS or out_of_budget(ctx):
        return {"gaps": []}
    prompt = f"{REFLECT_PROMPT}\n\nQuestion: {question_of(state)}\n{render_evidence(state.get('evidence', []), 20_000)}"
    try:
        out = await ctx.llm_factory("agent", dict(state)).with_structured_output(Reflection).ainvoke(
            [SystemMessage(prompt), *user_visible_history(state.get("messages", []))[-2:]], config=config)
        r = out if isinstance(out, Reflection) else Reflection.model_validate(out)
    except Exception:  # noqa: BLE001 - "no gaps" on failure: go write the answer with what we have
        return {"gaps": []}
    return {"gaps": [] if r.sufficient else [g.strip() for g in r.gaps if g.strip()]}


def after_reflect(state: SupervisorState) -> str:
    return "plan_more" if state.get("gaps") else END


async def plan_more(state: SupervisorState, config: RunnableConfig) -> dict[str, Any]:
    rnd = state.get("research_round", 0) + 1
    gaps = (state.get("gaps") or [])[:MAX_QUERIES]
    done = await step(config, f"plan-{rnd}", "Following up on gaps", "done", gaps)
    return {"plan": gaps, "research_round": rnd, "gaps": [], "agent_steps": [done]}


def build_deep_research() -> Any:
    """Compiled without its own checkpointer: it inherits the parent graph's."""
    g = StateGraph(SupervisorState)
    for name, fn in (("plan", plan), ("gather_one", gather_one), ("read", read), ("reflect", reflect),
                     ("plan_more", plan_more)):
        g.add_node(name, fn)
    g.add_edge(START, "plan")
    g.add_conditional_edges("plan", fan_out, ["gather_one"])
    g.add_conditional_edges("plan_more", fan_out, ["gather_one"])
    g.add_edge("gather_one", "read")
    g.add_edge("read", "reflect")
    g.add_conditional_edges("reflect", after_reflect, {"plan_more": "plan_more", END: END})
    return g.compile()
