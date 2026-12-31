"""Hybrid retrieval: pgvector cosine + full-text rank, fused with Reciprocal Rank Fusion (doc 02, 2.5).

Access control lives in the caller: `collection_ids` must come from the verified tool token's `cols` claim.
The query always filters on it, so a collection that is not in the token can never be returned.
"""
from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row

RRF_K = 60
CANDIDATES = 40  # per ranker, before fusion

HYBRID_SQL = """
WITH vec AS (
    SELECT id, row_number() OVER (ORDER BY embedding <=> %(q)s::vector) AS r
      FROM document_chunks WHERE collection_id = ANY(%(cols)s::uuid[])
     ORDER BY embedding <=> %(q)s::vector LIMIT %(n)s
), kw AS (
    SELECT c.id, row_number() OVER (ORDER BY ts_rank_cd(c.content_tsv, tq.q) DESC) AS r
      FROM document_chunks c, websearch_to_tsquery('english', %(text)s) AS tq(q)
     WHERE c.collection_id = ANY(%(cols)s::uuid[]) AND c.content_tsv @@ tq.q
     ORDER BY ts_rank_cd(c.content_tsv, tq.q) DESC LIMIT %(n)s
), fused AS (
    SELECT id, sum(1.0 / (%(k)s + r)) AS score FROM (SELECT * FROM vec UNION ALL SELECT * FROM kw) u GROUP BY id
)
SELECT c.id AS chunk_id, c.document_id, d.filename, c.content, c.page_start, c.page_end, c.heading_path,
       f.score::float8 AS score
  FROM fused f JOIN document_chunks c ON c.id = f.id JOIN documents d ON d.id = c.document_id
 ORDER BY f.score DESC, c.id LIMIT %(top_k)s
"""


def vector_literal(vec: list[float]) -> str:
    return "[" + ",".join(f"{x:.7g}" for x in vec) + "]"


async def hybrid_search(
    conn: Any, query: str, query_vec: list[float], collection_ids: list[str], top_k: int = 8
) -> list[dict[str, Any]]:
    if not collection_ids or not query.strip():
        return []
    params = {"q": vector_literal(query_vec), "text": query, "cols": list(collection_ids), "n": CANDIDATES,
              "k": RRF_K, "top_k": max(1, min(top_k, 20))}
    async with conn.cursor(row_factory=dict_row) as cur:
        try:  # pgvector >= 0.8: keep scanning so a filtered query still returns enough rows
            await cur.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
        except Exception:  # noqa: BLE001 - older pgvector: fall back to the plain scan
            await conn.rollback()
        await cur.execute(HYBRID_SQL, params)
        return await cur.fetchall()


def to_envelope(hits: list[dict[str, Any]]) -> dict[str, Any]:
    """Shape results as the shared tool envelope: numbered [S#] text plus sources the backend will renumber."""
    sources = [{"kind": "rag", "title": h["filename"], "doc_id": str(h["document_id"]),
                "chunk_id": str(h["chunk_id"]), "page": h["page_start"], "snippet": h["content"][:400]}
               for h in hits]
    blocks = []
    for i, h in enumerate(hits, 1):
        where = f" p.{h['page_start']}" if h["page_start"] else ""
        path = f" ({' > '.join(h['heading_path'])})" if h["heading_path"] else ""
        blocks.append(f"[S{i}] {h['filename']}{where}{path}\n{h['content']}")
    return {"text": "\n\n".join(blocks) or "No matching passages.", "sources": sources,
            "summary": f"{len(hits)} passages"}
