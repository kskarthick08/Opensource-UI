"""Query-time embedding (doc 02: one fixed dimension per column). Ingestion has its own batch adapter in app.ingest."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

EMBED_DIM = 768

Embedder = Callable[[list[str]], Awaitable[list[list[float]]]]


class EmbeddingDimensionError(ValueError):
    """The model returned a vector that does not fit `vector(768)`. Fail loudly instead of corrupting the index."""


def check_dim(vectors: list[list[float]], dim: int = EMBED_DIM) -> list[list[float]]:
    for v in vectors:
        if len(v) != dim:
            raise EmbeddingDimensionError(f"expected {dim}-d embeddings, got {len(v)}-d")
    return vectors


async def embed_query(embed: Embedder, text: str) -> list[float]:
    """Embed one query string with the shared embedder and verify the dimension."""
    (vec,) = check_dim(await embed([text]))
    return vec


def get_embedder(deps: Any) -> Embedder:
    """Lazily built so API start-up never needs Vertex AI credentials. Tests inject `deps.extras['embed']`."""
    if "embed" not in deps.extras:
        from app.core.config import get_settings
        from app.ingest.adapters import vertex_embedder

        deps.extras["embed"] = vertex_embedder(get_settings())
    return deps.extras["embed"]
