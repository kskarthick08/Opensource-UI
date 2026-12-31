"""`POST /search` (doc 05, 5.8): hybrid retrieval over collections the caller may read."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api.knowledge import as_uuids
from app.core.deps import Deps, current_user, get_deps, rate_limit
from app.core.errors import ApiError
from app.rag.embed import embed_query, get_embedder
from app.rag.search import hybrid_search

router = APIRouter()


class SearchIn(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    collection_ids: list[str] = Field(min_length=1, max_length=50)
    top_k: int = Field(default=8, ge=1, le=20)
    filters: dict[str, Any] = Field(default_factory=dict)
    rerank: bool = False  # accepted for contract compatibility; no reranker is configured, so it is a no-op


async def readable_collection_ids(conn: Any, user_id: Any, requested: list[str]) -> list[str]:
    """Requested collections the user owns or that are shared/public. Everything else is silently dropped."""
    ids = as_uuids(requested)
    if not ids:
        return []
    cur = await conn.execute(
        """SELECT id FROM collections
            WHERE id = ANY(%s::uuid[]) AND (owner_id = %s OR visibility IN ('shared', 'public'))""",
        (ids, user_id))
    return [str(r["id"]) for r in await cur.fetchall()]


@router.post("/search", dependencies=[Depends(rate_limit("search", 60))])
async def search(body: SearchIn, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    meta = body.filters.get("metadata") if isinstance(body.filters.get("metadata"), dict) else {}
    async with deps.pool.connection() as conn:
        cols = await readable_collection_ids(conn, user["id"], body.collection_ids)
        if not cols:
            raise ApiError(403, "forbidden", "No accessible collections")
        vec = await embed_query(get_embedder(deps), body.query)
        hits = await hybrid_search(conn, body.query, vec, cols, top_k=body.top_k, metadata=meta)
    return {"items": [
        {"chunk_id": str(h["chunk_id"]), "document_id": str(h["document_id"]), "filename": h["filename"],
         "content": h["content"], "page_start": h["page_start"], "page_end": h["page_end"],
         "heading_path": list(h["heading_path"] or []), "score": h["score"],
         "dense_rank": h["dense_rank"], "sparse_rank": h["sparse_rank"]} for h in hits]}
