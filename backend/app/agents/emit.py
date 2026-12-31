"""Publish UI events from graph nodes (doc 03, 3.9).

`adispatch_custom_event` always surfaces in `astream_events(v2)` as `on_custom_event`.
`config` is passed explicitly because on Python < 3.11 the callback context does not propagate otherwise.
"""
from __future__ import annotations

from typing import Any

from langchain_core.callbacks.manager import adispatch_custom_event


async def emit(kind: str, payload: dict[str, Any], config: Any) -> None:
    await adispatch_custom_event(kind, payload, config=config)
