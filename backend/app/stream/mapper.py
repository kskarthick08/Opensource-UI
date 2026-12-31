"""Bridge: LangGraph astream_events(v2) -> typed SSE events on the outbox (doc 03, 3.9)."""
from __future__ import annotations

import time
from typing import Any

from app.stream.accumulator import RunAccumulator
from app.stream.outbox import Outbox
from app.stream.think_splitter import ThinkSplitter

STREAM_NODES = {"synthesizer"}  # only this node's LLM stream becomes token / thinking
FORWARD = {
    "agent_step",
    "mcp_tool_start",
    "mcp_tool_end",
    "citation",
    "artifact",
    "memory_saved",
    "interrupt",
}


def text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            b.get("text", "") if isinstance(b, dict) and b.get("type") == "text" else (b if isinstance(b, str) else "")
            for b in content
        )
    return ""


async def pending_interrupt(graph: Any, config: dict[str, Any]) -> dict[str, Any] | None:
    """Return the first pending interrupt payload, if the graph paused on interrupt()."""
    try:
        state = await graph.aget_state(config)
    except Exception:
        return None
    for task in getattr(state, "tasks", ()) or ():
        for intr in getattr(task, "interrupts", ()) or ():
            value = getattr(intr, "value", None)
            if isinstance(value, dict):
                return {"id": getattr(intr, "id", None) or value.get("id", "interrupt"), **value}
    return None


async def map_events(
    graph: Any,
    inputs: Any,
    config: dict[str, Any],
    reasoning_format: str,
    out: Outbox,
    acc: RunAccumulator,
) -> None:
    splitter = ThinkSplitter() if reasoning_format == "think_tags" else None
    started = time.monotonic()

    def push(kind: str, text: str) -> None:
        if not text:
            return
        if kind == "token" and acc.ttft_ms is None:
            acc.ttft_ms = int((time.monotonic() - started) * 1000)
        acc.on_text(kind, text)
        out.put(kind, {"t": text})

    try:
        async for ev in graph.astream_events(inputs, config, version="v2"):
            name = ev["event"]
            node = (ev.get("metadata") or {}).get("langgraph_node")

            if name == "on_chat_model_stream" and node in STREAM_NODES:
                chunk = ev["data"]["chunk"]
                push("thinking", (getattr(chunk, "additional_kwargs", {}) or {}).get("reasoning_content") or "")
                text = text_of(chunk.content)
                if splitter:
                    for kind, piece in splitter.feed(text):
                        push(kind, piece)
                else:
                    push("token", text)

            elif name == "on_chat_model_end" and node in STREAM_NODES:
                if splitter:
                    for kind, piece in splitter.flush():
                        push(kind, piece)
                acc.add_usage(getattr(ev["data"].get("output"), "usage_metadata", None) or {})

            elif name == "on_chat_model_end":  # router, planner, extractor: count tokens only
                acc.add_usage(getattr(ev["data"].get("output"), "usage_metadata", None) or {}, hidden=True)

            elif name == "on_custom_event" and ev.get("name") in FORWARD:
                out.put(ev["name"], ev["data"])
                acc.on_custom(ev["name"], ev["data"])

        payload = await pending_interrupt(graph, config)
        if payload:
            acc.on_custom("interrupt", payload)
            out.put("interrupt", payload)
    finally:
        out.close()
