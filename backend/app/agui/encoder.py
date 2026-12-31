"""AG-UI SSE encoder — converts LangGraph astream_events to AG-UI protocol SSE events.

Mirrors NTT_Data_Hackathon_27/backend/app/agui/encoder.py adapted for MOA's existing
streaming primitives and psycopg3 pool.

The AG-UI protocol event types emitted:
  RUN_STARTED        — before the first node executes
  STATE_DELTA        — incremental state updates (ui_blocks, aml_ui_blocks, sub_results)
  TEXT_MESSAGE_START — assistant message starts
  TEXT_MESSAGE_DELTA — streaming text chunks
  TEXT_MESSAGE_END   — message complete
  TOOL_CALL_START    — MCP / tool call begins
  TOOL_CALL_END      — MCP / tool call ends
  RUN_FINISHED       — graph completed
  RUN_ERROR          — graph raised an exception
  CUSTOM             — arbitrary custom events (agent_step, citation, artifact, etc.)
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from typing import Any, AsyncIterator, Optional

log = logging.getLogger("moa.agui.encoder")

# ---------------------------------------------------------------------------
# SSE frame formatter
# ---------------------------------------------------------------------------

def _sse(event_type: str, data: Any, event_id: Optional[str] = None) -> str:
    """Format one Server-Sent Events frame."""
    payload = json.dumps(data, default=str)
    lines = []
    if event_id:
        lines.append(f"id: {event_id}")
    lines.append(f"event: {event_type}")
    lines.append(f"data: {payload}")
    lines.append("")  # blank line to end the frame
    lines.append("")
    return "\n".join(lines)


def _ping() -> str:
    return ": ping\n\n"


# ---------------------------------------------------------------------------
# Main streaming function
# ---------------------------------------------------------------------------

async def stream_graph_to_agui(
    graph,
    input_state: Any,
    config: dict,
    *,
    run_id: str,
    thread_id: str,
    db=None,                 # optional psycopg connection — not required
) -> AsyncIterator[str]:
    """
    Stream a LangGraph graph execution as AG-UI protocol SSE events.

    Usage:
        async for chunk in stream_graph_to_agui(graph, state, config, ...):
            yield chunk

    The function yields raw SSE string frames suitable for a StreamingResponse.
    """
    seq = 0

    def frame(event_type: str, data: Any) -> str:
        nonlocal seq
        seq += 1
        return _sse(event_type, {"seq": seq, "run_id": run_id, "thread_id": thread_id, **data})

    # ── RUN_STARTED ──────────────────────────────────────────────────────────
    yield frame("RUN_STARTED", {
        "run_id": run_id,
        "thread_id": thread_id,
        "timestamp": time.time(),
    })

    last_ping = time.monotonic()
    text_started = False

    try:
        async for event in graph.astream_events(input_state, config=config, version="v2"):
            # Keep-alive ping every 15 seconds
            now = time.monotonic()
            if now - last_ping > 15:
                yield _ping()
                last_ping = now

            event_name: str = event.get("event", "")
            node_name: str = (event.get("metadata") or {}).get("langgraph_node", "")
            data = event.get("data", {})

            # ── Streaming text tokens (synthesizer only) ──────────────────
            if event_name == "on_chat_model_stream" and node_name in ("synthesizer", "responder"):
                chunk = data.get("chunk")
                text = ""
                if chunk and hasattr(chunk, "content"):
                    if isinstance(chunk.content, str):
                        text = chunk.content
                    elif isinstance(chunk.content, list):
                        text = "".join(
                            b.get("text", "") for b in chunk.content
                            if isinstance(b, dict) and b.get("type") == "text"
                        )
                if text:
                    if not text_started:
                        yield frame("TEXT_MESSAGE_START", {"message_id": run_id})
                        text_started = True
                    yield frame("TEXT_MESSAGE_DELTA", {"delta": text})

            # ── End of model stream ───────────────────────────────────────
            elif event_name == "on_chat_model_end" and node_name in ("synthesizer", "responder"):
                if text_started:
                    yield frame("TEXT_MESSAGE_END", {"message_id": run_id})
                    text_started = False

            # ── Custom events (agent_step, mcp_tool_*, citation, etc.) ────
            elif event_name == "on_custom_event":
                custom_name = event.get("name", "")
                yield frame("CUSTOM", {"event_name": custom_name, "payload": data})

            # ── State updates (ui_blocks, aml_ui_blocks, sub_results) ─────
            elif event_name == "on_chain_end":
                output = data.get("output") or {}
                if isinstance(output, dict):
                    state_delta: dict = {}
                    if "ui_blocks" in output:
                        state_delta["ui_blocks"] = output["ui_blocks"]
                    if "aml_ui_blocks" in output:
                        state_delta["aml_ui_blocks"] = output["aml_ui_blocks"]
                    if "sub_results" in output:
                        state_delta["sub_results"] = output["sub_results"]
                    if "final_response" in output:
                        state_delta["final_response"] = output["final_response"]
                    if "discernment_score" in output:
                        state_delta["discernment_score"] = output["discernment_score"]
                    if "pending_approval" in output and output["pending_approval"]:
                        yield frame("APPROVAL_REQUEST", {
                            "approval_id": str(uuid.uuid4()),
                            "payload": output["pending_approval"],
                        })
                    if state_delta:
                        yield frame("STATE_DELTA", state_delta)

            # ── Tool call start ───────────────────────────────────────────
            elif event_name == "on_tool_start":
                tool_name = event.get("name", "unknown_tool")
                run_id_tool = (event.get("run_id") or str(uuid.uuid4()))
                yield frame("TOOL_CALL_START", {
                    "tool_call_id": run_id_tool,
                    "tool_name": tool_name,
                    "args": data.get("input", {}),
                })

            # ── Tool call end ─────────────────────────────────────────────
            elif event_name == "on_tool_end":
                tool_name = event.get("name", "unknown_tool")
                run_id_tool = (event.get("run_id") or str(uuid.uuid4()))
                output_val = data.get("output")
                yield frame("TOOL_CALL_END", {
                    "tool_call_id": run_id_tool,
                    "tool_name": tool_name,
                    "output": str(output_val)[:500] if output_val is not None else None,
                })

            # ── Interrupt (HITL pause) ────────────────────────────────────
            elif event_name == "on_chain_stream":
                # Detect LangGraph interrupts in the stream
                chunk = data.get("chunk") or {}
                if isinstance(chunk, dict) and chunk.get("__interrupt__"):
                    interrupt_data = chunk["__interrupt__"]
                    yield frame("APPROVAL_REQUEST", {
                        "approval_id": str(uuid.uuid4()),
                        "interrupt_type": "hitl",
                        "payload": interrupt_data if isinstance(interrupt_data, dict) else {"data": str(interrupt_data)},
                    })

    except Exception as exc:
        # Check for GraphInterrupt (HITL pause — not a real error)
        exc_name = type(exc).__name__
        if "GraphInterrupt" in exc_name or "interrupt" in exc_name.lower():
            yield frame("APPROVAL_REQUEST", {
                "approval_id": str(uuid.uuid4()),
                "interrupt_type": "hitl",
                "payload": {"message": "Graph paused for human review."},
            })
        else:
            log.exception("stream_graph_to_agui_error", extra={"run_id": run_id})
            yield frame("RUN_ERROR", {
                "error": str(exc)[:500],
                "error_type": exc_name,
            })
            return

    # ── RUN_FINISHED ─────────────────────────────────────────────────────────
    yield frame("RUN_FINISHED", {
        "run_id": run_id,
        "thread_id": thread_id,
        "timestamp": time.time(),
    })
