"""Hybrid retrieval for `POST /search` (doc 05, 5.8): pgvector cosine + full-text, fused with RRF (doc 02, 2.5).

The rag MCP server has its own copy because MCP servers never import from `backend/`. This one additionally reports
each hit's dense and sparse rank and supports a document-metadata filter. Access control is the caller's job:
`collection_ids` must already be resolved against what the user may read.
"""
from __future__ import annotations

from typing import Any

from psycopg.types.json import Jsonb

RRF_K = 60
CANDIDATES = 40  # per ranker, before fusion
MAX_TOP_K = 20

HYBRID_SQL = """
WITH dense AS (
    SELECT c.id, row_number() OVER (ORDER BY c.embedding <=> %(q)s::vector) AS r
      FROM document_chunks c JOIN documents d ON d.id = c.document_id
     WHERE c.collection_id = ANY(%(cols)s::uuid[]) AND d.status = 'ready' AND d.metadata @> %(meta)s::jsonb
     ORDER BY c.embedding <=> %(q)s::vector LIMIT %(n)s
), sparse AS (
    SELECT c.id, row_number() OVER (ORDER BY ts_rank_cd(c.content_tsv, tq.q) DESC) AS r
      FROM document_chunks c JOIN documents d ON d.id = c.document_id,
           websearch_to_tsquery('english', %(text)s) AS tq(q)
     WHERE c.collection_id = ANY(%(cols)s::uuid[]) AND d.status = 'ready' AND d.metadata @> %(meta)s::jsonb
       AND c.content_tsv @@ tq.q
     ORDER BY ts_rank_cd(c.content_tsv, tq.q) DESC LIMIT %(n)s
), fused AS (
    SELECT COALESCE(dn.id, sp.id) AS id,
           COALESCE(1.0 / (%(k)s + dn.r), 0) + COALESCE(1.0 / (%(k)s + sp.r), 0) AS score,
           dn.r AS dense_rank, sp.r AS sparse_rank
      FROM dense dn FULL OUTER JOIN sparse sp ON sp.id = dn.id
)
SELECT c.id AS chunk_id, c.document_id, d.filename, c.content, c.page_start, c.page_end, c.heading_path,
       f.score::float8 AS score, f.dense_rank, f.sparse_rank
  FROM fused f JOIN document_chunks c ON c.id = f.id JOIN documents d ON d.id = c.document_id
 ORDER BY f.score DESC, c.id LIMIT %(top_k)s
"""


def vector_literal(vec: list[float]) -> str:
    return "[" + ",".join(f"{x:.7g}" for x in vec) + "]"


async def hybrid_search(
    conn: Any, query: str, query_vec: list[float], collection_ids: list[str], *,
    top_k: int = 8, metadata: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Top hits across the given collections. Returns [] for an empty query or no collections."""
    if not collection_ids or not query.strip():
        return []
    params = {
        "q": vector_literal(query_vec), "text": query, "cols": [str(c) for c in collection_ids],
        "meta": Jsonb(metadata or {}), "n": CANDIDATES, "k": RRF_K, "top_k": max(1, min(top_k, MAX_TOP_K)),
    }
    async with conn.transaction():  # SET LOCAL needs a transaction to scope it
        try:  # pgvector >= 0.8: keep scanning so a filtered query still returns enough rows
            async with conn.transaction():  # savepoint: a failure here must not poison the outer transaction
                await conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
        except Exception:  # noqa: BLE001 - older pgvector: plain scan
            pass
        cur = await conn.execute(HYBRID_SQL, params)
        return await cur.fetchall()
