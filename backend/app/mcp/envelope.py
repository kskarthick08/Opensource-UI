"""Normalize MCP tool output into the Envelope shape (doc 03, 3.6).

Built-in servers return a JSON Envelope. Everything else is plain text with no sources.
"""
from __future__ import annotations

import json
from typing import Any


def raw_text(raw: Any) -> str:
    """Flatten what langchain-mcp-adapters returns (str, content blocks, or (content, artifact)) to text."""
    if isinstance(raw, tuple) and raw:
        raw = raw[0]
    if isinstance(raw, str):
        return raw
    if isinstance(raw, list):
        parts: list[str] = []
        for block in raw:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type", "text") == "text":
                parts.append(str(block.get("text", "")))
            elif hasattr(block, "text"):
                parts.append(str(block.text))
        return "\n".join(p for p in parts if p)
    return str(raw)


def parse_envelope(raw: Any, *, builtin: bool) -> dict[str, Any]:
    """Return {"text", "sources", "files", "summary"}. Third-party output never yields sources or files."""
    text = raw_text(raw)
    if builtin:
        try:
            data = json.loads(text)
        except (ValueError, TypeError):
            data = None
        if isinstance(data, dict) and isinstance(data.get("text"), str):
            sources = [s for s in data.get("sources", []) if isinstance(s, dict) and s.get("kind") in ("web", "rag")]
            files = [f for f in data.get("files", []) if isinstance(f, dict) and f.get("object_key")]
            return {"text": data["text"], "sources": sources, "files": files, "summary": str(data.get("summary") or "")}
    return {"text": text, "sources": [], "files": [], "summary": ""}
