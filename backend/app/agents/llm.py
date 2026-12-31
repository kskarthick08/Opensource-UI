"""Vertex AI model factory (doc 03, 3.13). Authenticates with Application Default Credentials: no API key."""
from __future__ import annotations

from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel

ROLE_DEFAULTS: dict[str, tuple[str | None, float | None]] = {
    "router": ("gemini-2.5-flash", 0.0),  # structured output, cheap and fast
    "agent": ("gemini-2.5-flash", 0.2),  # specialists, planner, reflector, extractors
    "answer": (None, None),  # the user-selected model and persona sampling
}


def make_chat_model(
    *,
    role: str,
    upstream_name: str | None,
    temperature: float | None = None,
    top_p: float | None = None,
    max_tokens: int | None = None,
) -> BaseChatModel:
    """Build a ChatVertexAI for a role. `upstream_name` is the resolved models.upstream_name (never client input)."""
    from langchain_google_vertexai import ChatVertexAI  # lazy: heavy import

    from app.core.config import get_settings

    settings = get_settings()
    override, role_temp = ROLE_DEFAULTS[role]
    kwargs: dict[str, Any] = {
        "model_name": override or upstream_name or "gemini-2.5-flash",
        "project": settings.google_cloud_project or None,
        "location": settings.google_cloud_location,
        "temperature": role_temp if role_temp is not None else temperature,
        "streaming": role == "answer",
    }
    if role == "answer":
        if top_p is not None:
            kwargs["top_p"] = top_p
        if max_tokens is not None:
            kwargs["max_output_tokens"] = max_tokens
    return ChatVertexAI(**{k: v for k, v in kwargs.items() if v is not None})


def make_embedder() -> Any:
    from langchain_google_vertexai import VertexAIEmbeddings  # lazy

    from app.core.config import get_settings

    s = get_settings()
    return VertexAIEmbeddings(
        model_name=s.embedding_model, project=s.google_cloud_project or None, location=s.google_cloud_location
    )
