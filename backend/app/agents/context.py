"""Per-run dependencies, passed through config["configurable"]["ctx"] (never stored in graph state)."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel

from app.agents.citations import CitationRegistry

# (role, state) -> chat model. Production uses Vertex AI (app.agents.llm); tests inject a fake.
LlmFactory = Callable[[str, dict[str, Any]], BaseChatModel]


@dataclass
class RunContext:
    llm_factory: LlmFactory
    cancel: asyncio.Event = field(default_factory=asyncio.Event)
    citations: CitationRegistry = field(default_factory=CitationRegistry)
    toolset: Any = None  # McpToolset, added in phase 3
    extras: dict[str, Any] = field(default_factory=dict)


def get_ctx(config: Any) -> RunContext:
    return config["configurable"]["ctx"]
