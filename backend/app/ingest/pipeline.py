"""Document ingestion (roadmap phase 4): fetch from object storage, parse, chunk, embed, bulk insert.

`ingest_document` is idempotent (it replaces any existing chunks) and always leaves the document in `ready` or
`failed`. Storage and the embedder are looked up in the worker context, so tests run without MinIO or Vertex AI.
"""
from __future__ import annotations

import asyncio
import io
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from app.ingest.chunking import Block, Chunk, chunk_blocks, parse_plain

log = logging.getLogger("moa.ingest")

EMBED_DIM = 768
EMBED_BATCH = 32
MAX_CHUNKS = 5000
PLAIN_TYPES = {"text/plain", "text/markdown", "text/x-markdown"}
PLAIN_SUFFIXES = (".txt", ".md", ".markdown")

Embedder = Callable[[list[str]], Awaitable[list[list[float]]]]
Fetcher = Callable[[str], Awaitable[bytes]]


class IngestError(Exception):
    """A user-facing failure (unsupported type, empty document). The message is stored on the document row."""


def is_plain(filename: str, mime: str) -> bool:
    return mime in PLAIN_TYPES or filename.lower().endswith(PLAIN_SUFFIXES)


def parse_with_docling(data: bytes, filename: str) -> tuple[list[Block], int | None]:
    """Rich formats (PDF, DOCX, PPTX, HTML...) through Docling. Heavy: only ever called inside the worker."""
    try:
        from docling.datamodel.base_models import DocumentStream
        from docling.document_converter import DocumentConverter
    except ImportError as exc:
        raise IngestError("This file type needs the ingestion worker image (Docling is not installed)") from exc

    result = DocumentConverter().convert(DocumentStream(name=filename, stream=io.BytesIO(data)))
    doc, blocks, path = result.document, [], []
    pages: set[int] = set()
    for item, level in doc.iterate_items():
        label = str(getattr(item, "label", "")).lower()
        page = item.prov[0].page_no if getattr(item, "prov", None) else None
        if page:
            pages.add(page)
        if "table" in label:
            text, kind = item.export_to_markdown(doc), "table"
        else:
            text, kind = getattr(item, "text", "") or "", "code" if "code" in label else "text"
        if "heading" in label or "title" in label or "section_header" in label:
            path = [*path[: max(level - 1, 0)], text.strip()]
            continue
        if text.strip():
            blocks.append(Block(text, kind, page, list(path)))
    return blocks, (max(pages) if pages else None)


async def parse(data: bytes, filename: str, mime: str) -> tuple[list[Block], int | None]:
    if is_plain(filename, mime):
        return parse_plain(data.decode("utf-8", errors="replace")), None
    return await asyncio.to_thread(parse_with_docling, data, filename)  # never block the event loop


def vector_literal(vec: list[float]) -> str:
    return "[" + ",".join(f"{x:.7g}" for x in vec) + "]"


async def embed_all(chunks: list[Chunk], embed: Embedder, on_progress: Callable[[int], Awaitable[None]]) -> list[list[float]]:
    vectors: list[list[float]] = []
    for i in range(0, len(chunks), EMBED_BATCH):
        batch = await embed([c.embed_text for c in chunks[i:i + EMBED_BATCH]])
        if len(batch) != len(chunks[i:i + EMBED_BATCH]) or any(len(v) != EMBED_DIM for v in batch):
            raise IngestError(f"embedding model must return {EMBED_DIM}-dimensional vectors")  # fail loudly
        vectors += batch
        await on_progress(len(vectors))
    return vectors


async def set_state(pool: Any, document_id: str, **fields: Any) -> None:
    cols = ", ".join(f"{k} = %({k})s" for k in fields)
    async with pool.connection() as conn:
        await conn.execute(f"UPDATE documents SET {cols}, updated_at = now() WHERE id = %(id)s",
                           {**fields, "id": document_id})


async def ingest_document(ctx: dict[str, Any], document_id: str) -> int:
    """Returns the number of chunks stored. Raises nothing for user-level failures: they land on the row."""
    pool, fetch, embed = ctx["pool"], ctx["fetch_object"], ctx["embed"]
    async with pool.connection() as conn:
        cur = await conn.execute(
            """SELECT d.filename, d.mime_type, d.object_key, c.settings, c.id AS collection_id
                 FROM documents d JOIN collections c ON c.id = d.collection_id WHERE d.id = %s""", (document_id,))
        doc = await cur.fetchone()
    if doc is None:
        return 0
    try:
        await set_state(pool, document_id, status="processing", progress=5, error=None)
        data = await fetch(doc["object_key"])
        blocks, pages = await parse(data, doc["filename"], doc["mime_type"])
        size = int((doc["settings"] or {}).get("chunk_size", 800))
        overlap = int((doc["settings"] or {}).get("chunk_overlap", 100))
        chunks = chunk_blocks(blocks, max_tokens=size, overlap_tokens=overlap)[:MAX_CHUNKS]
        if not chunks:
            raise IngestError("No readable text was found in this document")
        await set_state(pool, document_id, progress=20)

        async def progress(done: int) -> None:
            await set_state(pool, document_id, progress=20 + int(70 * done / len(chunks)))

        vectors = await embed_all(chunks, embed, progress)
        model = ctx.get("embedding_model", "text-embedding-005")
        async with pool.connection() as conn, conn.transaction():
            await conn.execute("DELETE FROM document_chunks WHERE document_id = %s", (document_id,))  # idempotent
            async with conn.cursor() as cur:
                await cur.executemany(
                    """INSERT INTO document_chunks (document_id, collection_id, chunk_index, content, token_count,
                           page_start, page_end, heading_path, embedding, embedding_model)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::vector, %s)""",
                    [(document_id, doc["collection_id"], c.index, c.content, c.token_count, c.page_start,
                      c.page_end, c.heading_path, vector_literal(v), model) for c, v in zip(chunks, vectors, strict=True)])
        await set_state(pool, document_id, status="ready", progress=100, chunk_count=len(chunks), page_count=pages)
        return len(chunks)
    except IngestError as exc:
        await set_state(pool, document_id, status="failed", error=str(exc)[:500])
    except Exception as exc:  # noqa: BLE001 - never leave a document stuck in `processing`
        log.exception("ingestion failed document_id=%s", document_id)
        await set_state(pool, document_id, status="failed", error=f"Processing failed ({type(exc).__name__})")
    return 0
