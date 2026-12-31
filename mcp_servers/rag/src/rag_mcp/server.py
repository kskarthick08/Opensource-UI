"""rag MCP server entry point (`rag-mcp`): hybrid search over the user's knowledge collections.

Trust model: the verified tool token's `cols` claim is the ONLY source of access. The database role is read-only,
and the query filters on the token's collections, so a tool argument can narrow the scope but never widen it.
"""
from __future__ import annotations

import os
from typing import Any

import jwt
from fastmcp.exceptions import ToolError
from moa_mcp_common.auth import claims
from moa_mcp_common.envelope import Envelope
from moa_mcp_common.server import build_server, run_http
from psycopg_pool import AsyncConnectionPool

from .search import hybrid_search, to_envelope

mcp = build_server("rag")
EMBED_DIM = 768
_pool: AsyncConnectionPool | None = None


def _require(scope: str) -> dict[str, Any]:
    try:
        c = claims()
    except (jwt.PyJWTError, KeyError) as exc:
        raise ToolError("unauthorized") from exc
    if scope not in c.get("scopes", []):
        raise ToolError(f"missing scope {scope}")
    return c


async def get_pool() -> AsyncConnectionPool:
    global _pool
    if _pool is None:
        _pool = AsyncConnectionPool(os.environ["DATABASE_URL"], min_size=1, max_size=4, open=False)
        await _pool.open()
    return _pool


async def embed_query(text: str) -> list[float]:
    """Query embedding through Vertex AI (ADC). The dimension is asserted so a model change fails loudly."""
    from langchain_google_vertexai import VertexAIEmbeddings

    model = VertexAIEmbeddings(
        model_name=os.environ.get("EMBEDDING_MODEL", "text-embedding-005"),
        project=os.environ.get("GOOGLE_CLOUD_PROJECT") or None,
        location=os.environ.get("GOOGLE_CLOUD_LOCATION", "us-central1"),
    )
    vec = await model.aembed_query(text)
    if len(vec) != EMBED_DIM:
        raise RuntimeError(f"embedding dimension {len(vec)} != {EMBED_DIM}")
    return list(vec)


def scope_of(token_cols: list[str], requested: list[str] | None) -> list[str]:
    """Requested collections narrow the token's scope. Anything outside it is dropped, never granted."""
    allowed = set(token_cols)
    return sorted(allowed & set(requested)) if requested else sorted(allowed)


@mcp.tool()
async def rag_search(query: str, collection_ids: list[str] | None = None, top_k: int = 8) -> Envelope:
    """Hybrid (vector + keyword) search over the user's documents. Returns passages with page numbers."""
    c = _require("rag:read")
    cols = scope_of(c.get("cols", []), collection_ids)
    if not cols:
        raise ToolError("no accessible collections")
    if not query.strip():
        raise ToolError("query must not be empty")
    vec = await embed_query(query)
    async with (await get_pool()).connection() as conn:
        hits = await hybrid_search(conn, query, vec, cols, top_k=min(top_k, 12))
    return to_envelope(hits)  # type: ignore[return-value]


@mcp.tool()
async def list_collections() -> Envelope:
    """List the knowledge collections available in this conversation."""
    c = _require("rag:read")
    cols = c.get("cols", [])
    if not cols:
        return {"text": "None.", "summary": "0 collections"}  # type: ignore[typeddict-item]
    async with (await get_pool()).connection() as conn:
        cur = await conn.execute(
            """SELECT c.name, count(d.id) AS docs FROM collections c
                 LEFT JOIN documents d ON d.collection_id = c.id AND d.status = 'ready'
                WHERE c.id = ANY(%s::uuid[]) GROUP BY c.id, c.name ORDER BY c.name""", (cols,))
        rows = await cur.fetchall()
    lines = [f"- {r[0]} ({r[1]} documents)" for r in rows]
    return {"text": "\n".join(lines) or "None.", "summary": f"{len(rows)} collections"}  # type: ignore[typeddict-item]


def main() -> None:
    run_http(mcp)


if __name__ == "__main__":
    main()
