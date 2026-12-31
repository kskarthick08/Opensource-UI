"""MCP tool execution node (doc 03, 3.6): one place for tracing, citation numbering and untrusted wrapping."""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.types import Command, interrupt

from app.agents.citations import remap_markers
from app.agents.context import get_ctx
from app.agents.emit import emit
from app.agents.state import SupervisorState
from app.mcp.client import redact
from app.mcp.envelope import parse_envelope

UNTRUSTED_OPEN = '<tool_result untrusted="true" server="{s}">'
UNTRUSTED_CLOSE = "</tool_result>"
MAX_RESULT_CHARS = 24_000


def wrap_untrusted(server: str, text: str) -> str:
    """Delimit tool output. A forged closing tag inside the text is neutralized so it cannot end the block early."""
    safe = text[:MAX_RESULT_CHARS].replace("</tool_result", "<\\/tool_result")
    return f"{UNTRUSTED_OPEN.format(s=server)}{safe}{UNTRUSTED_CLOSE}"


@dataclass
class ToolOutcome:
    message: ToolMessage
    cites: list[dict[str, Any]] = field(default_factory=list)
    arts: list[dict[str, Any]] = field(default_factory=list)
    text: str = ""  # the wrapped text the model sees
    ok: bool = True
    urls: list[str] = field(default_factory=list)  # source urls, for follow-up reads


async def execute_call(
    ctx: Any, call: dict[str, Any], agent: str, message_id: str, config: RunnableConfig
) -> ToolOutcome:
    """Run one tool call with full tracing. Shared by the generic tool node and the Deep Research subgraph."""
    tools = {t.name: t for t in ctx.toolset.tools} if ctx.toolset else {}
    tool = tools.get(call["name"])
    server, name = (call["name"].split("__", 1) + [""])[:2] if tool else ("unknown", call["name"])
    spec = ctx.toolset.servers.get(server) if ctx.toolset else None
    await emit("mcp_tool_start", {"id": call["id"], "server": server, "tool": name,
                                  "args": redact(call["args"]), "agent": agent}, config)
    started, ok, summary = time.monotonic(), True, ""
    sources: list[dict[str, Any]] = []
    files: list[dict[str, Any]] = []
    text = ""
    try:
        if ctx.cancel.is_set():
            raise asyncio.CancelledError
        if tool is None:
            raise ValueError(f"unknown tool {call['name']}")
        # Invoke with a full tool call so the adapter returns a ToolMessage that carries status=error
        # for MCP isError results, instead of plain content that would look like success.
        result = await tool.ainvoke(
            {"name": call["name"], "args": call["args"], "id": call["id"], "type": "tool_call"}, config=config
        )
        raw = result.content if isinstance(result, ToolMessage) else result
        failed = isinstance(result, ToolMessage) and result.status == "error"
        env = parse_envelope(raw, builtin=bool(spec and spec.builtin) and not failed)
        text, sources, files = env["text"], env["sources"], env["files"]
        summary = env["summary"] or text[:80]
        if failed:
            ok, text, summary = False, f"Tool error: {text}", text[:120]
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - a failed tool is information for the model, not a failed run
        ok, text, summary = False, f"Tool error: {exc}", str(exc)[:120]

    known = ctx.citations.valid_numbers()
    cites = [ctx.citations.register(**{k: v for k, v in s.items() if k != "kind"}, kind=s["kind"])
             for s in sources]
    text = remap_markers(text, {i + 1: c["n"] for i, c in enumerate(cites)})
    new_cites: list[dict[str, Any]] = []
    for c in cites:  # only sources first seen in this call; a re-read of a known source adds no new citation
        if c["n"] not in known and c not in new_cites:
            new_cites.append(c)
    text = wrap_untrusted(server, text)

    arts: list[dict[str, Any]] = []
    if files and ctx.extras.get("artifacts") is not None:
        made = [await ctx.extras["artifacts"].from_file(f, message_id=message_id) for f in files]
        arts = [a for a in made if a is not None]  # files whose key is not the caller's own are dropped
    for c in new_cites:  # citation events precede any use of their [n] marker
        await emit("citation", c, config)
    for a in arts:
        await emit("artifact", a, config)
    await emit("mcp_tool_end", {"id": call["id"], "server": server, "tool": name,
                                "status": "ok" if ok else "error", "summary": summary,
                                "duration_ms": int((time.monotonic() - started) * 1000)}, config)
    return ToolOutcome(ToolMessage(content=text, tool_call_id=call["id"], name=call["name"]), new_cites, arts, text,
                       ok, [c["url"] for c in cites if c.get("url")])


async def mcp_tools(state: SupervisorState, config: RunnableConfig) -> Command:
    ctx = get_ctx(config)
    last = state["messages"][-1]
    if not isinstance(last, AIMessage):
        return Command(goto=state.get("active_agent") or "supervisor")
    agent = state.get("active_agent") or "supervisor"

    # Human in the loop: ask BEFORE any event or side effect, because a resumed node re-executes from its start.
    # Calls are asked in order, so each interrupt() on resume receives the answer recorded for it.
    denied: set[str] = set()
    for call in last.tool_calls:
        spec_for_call = ctx.toolset.servers.get(call["name"].split("__", 1)[0]) if ctx.toolset else None
        if spec_for_call is not None and spec_for_call.requires_approval:
            decision = interrupt({
                "kind": "approval",
                "prompt": f"Allow {spec_for_call.display_name} to run {call['name'].split('__', 1)[-1]}?",
                "server": spec_for_call.name,
                "tool": call["name"].split("__", 1)[-1],
                "args": redact(call["args"]),
                "options": ["allow", "deny"],
            })
            if decision != "allow":
                denied.add(call["id"])

    async def run_one(call: dict[str, Any]) -> ToolOutcome:
        if call["id"] in denied:
            server, name = (call["name"].split("__", 1) + [""])[:2]
            await emit("mcp_tool_start", {"id": call["id"], "server": server, "tool": name,
                                          "args": redact(call["args"]), "agent": agent}, config)
            await emit("mcp_tool_end", {"id": call["id"], "server": server, "tool": name, "status": "error",
                                        "summary": "denied by user", "duration_ms": 0}, config)
            denial = wrap_untrusted(server, "The user denied this tool call. Do not retry it; continue without it.")
            return ToolOutcome(ToolMessage(content=denial, tool_call_id=call["id"], name=call["name"]), ok=False)
        return await execute_call(ctx, call, agent, state["assistant_message_id"], config)

    results = await asyncio.gather(*(run_one(c) for c in last.tool_calls))
    return Command(goto=agent, update={
        "messages": [r.message for r in results],
        "citations": [c for r in results for c in r.cites],
        "artifacts": [a for r in results for a in r.arts],
    })
