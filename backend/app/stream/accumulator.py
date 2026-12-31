"""Accumulates everything the client sees during a run, so persistence matches the UI (doc 03, 3.9)."""
from __future__ import annotations

from typing import Any


class RunAccumulator:
    def __init__(self) -> None:
        self.content = ""
        self.thinking = ""
        self.agent_steps: dict[str, dict[str, Any]] = {}
        self.mcp_calls: dict[str, dict[str, Any]] = {}
        self.citations: dict[int, dict[str, Any]] = {}
        self.artifacts: dict[str, dict[str, Any]] = {}
        self.usage: dict[str, int] = {"prompt_tokens": 0, "completion_tokens": 0, "reasoning_tokens": 0}
        self.hidden_usage: dict[str, int] = {"prompt_tokens": 0, "completion_tokens": 0, "reasoning_tokens": 0}
        self.ttft_ms: int | None = None
        self.interrupted = False
        self.interrupt_payload: dict[str, Any] | None = None

    # ---- text ---------------------------------------------------------------
    def on_text(self, kind: str, text: str) -> None:
        if kind == "token":
            self.content += text
        elif kind == "thinking":
            self.thinking += text

    # ---- custom events ------------------------------------------------------
    def on_custom(self, name: str, data: dict[str, Any]) -> None:
        if name == "agent_step":
            prev = self.agent_steps.get(data["id"], {})
            self.agent_steps[data["id"]] = {**prev, **data}  # same id updates in place, keeps order
        elif name == "mcp_tool_start":
            self.mcp_calls[data["id"]] = {**data, "status": "running"}
        elif name == "mcp_tool_end":
            prev = self.mcp_calls.get(data["id"], {})
            self.mcp_calls[data["id"]] = {**prev, **data}
        elif name == "citation":
            self.citations[data["n"]] = data
        elif name == "artifact":
            self.artifacts[data["id"]] = data
        elif name == "interrupt":
            self.interrupted = True
            self.interrupt_payload = data

    # ---- usage --------------------------------------------------------------
    def add_usage(self, meta: dict[str, Any], hidden: bool = False) -> None:
        target = self.hidden_usage if hidden else self.usage
        target["prompt_tokens"] += int(meta.get("input_tokens", 0) or 0)
        target["completion_tokens"] += int(meta.get("output_tokens", 0) or 0)
        details = meta.get("output_token_details") or {}
        target["reasoning_tokens"] += int(details.get("reasoning", 0) or 0)

    # ---- finalisation -------------------------------------------------------
    def finalize_calls(self) -> None:
        """Mark tool calls with no matching end as interrupted, so no badge spins forever."""
        for call in self.mcp_calls.values():
            if call.get("status") == "running":
                call["status"] = "error"
                call["summary"] = "interrupted"

    def snapshot(self) -> dict[str, Any]:
        """Values to persist on the assistant message row."""
        self.finalize_calls()
        usage = dict(self.usage)
        if self.ttft_ms is not None:
            usage["ttft_ms"] = self.ttft_ms
        return {
            "content": self.content,
            "thinking_content": self.thinking or None,
            "agent_steps": list(self.agent_steps.values()),
            "mcp_tool_calls": list(self.mcp_calls.values()),
            "citations": [self.citations[n] for n in sorted(self.citations)],
            "artifacts": list(self.artifacts.values()),
            "usage": usage,
        }
