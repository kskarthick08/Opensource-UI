"""Knowledge base endpoints (doc 05, 5.9): collections and documents. Everything is scoped to the owner."""
from __future__ import annotations

import hashlib
import logging
import re
import uuid
from typing import Any

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.deps import Deps, current_user, get_deps
from app.core.errors import ApiError

log = logging.getLogger("moa.knowledge")
router = APIRouter()

MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_FILES_PER_REQUEST = 20
ALLOWED_SUFFIXES = (".pdf", ".docx", ".pptx", ".xlsx", ".html", ".htm", ".md", ".markdown", ".txt", ".csv")
COLLECTION_COLS = "id, name, description, visibility, settings, created_at, updated_at"
DOCUMENT_COLS = ("id, collection_id, filename, mime_type, size_bytes, status, progress, error, page_count, "
                 "chunk_count, metadata, created_at, updated_at")


class CollectionIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    visibility: str = Field(default="private", pattern="^(private|shared|public)$")
    settings: dict[str, int] | None = None


class CollectionPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    visibility: str | None = Field(default=None, pattern="^(private|shared|public)$")
    settings: dict[str, int] | None = None


def get_store(deps: Deps) -> Any:
    if "store" not in deps.extras:  # created lazily so API start-up never needs MinIO
        from app.ingest.adapters import ObjectStore

        deps.extras["store"] = ObjectStore(get_settings())
    return deps.extras["store"]


def valid_settings(s: dict[str, int] | None) -> dict[str, int] | None:
    if s is None:
        return None
    size, overlap = s.get("chunk_size", 800), s.get("chunk_overlap", 100)
    if not (100 <= size <= 4000) or not (0 <= overlap <= size // 2):
        raise ApiError(422, "validation_error", "chunk_size must be 100-4000 and chunk_overlap at most half of it")
    return {"chunk_size": size, "chunk_overlap": overlap}


def safe_name(name: str) -> str:
    base = re.sub(r"[^A-Za-z0-9._ -]", "_", (name or "file").split("/")[-1].split("\\")[-1]).strip(" .")
    return base[:150] or "file"


async def owned_collection(conn: Any, user: dict[str, Any], collection_id: str) -> dict[str, Any]:
    try:
        uuid.UUID(collection_id)
    except ValueError:
        raise ApiError(404, "not_found", "Collection not found") from None
    cur = await conn.execute(f"SELECT {COLLECTION_COLS} FROM collections WHERE id = %s AND owner_id = %s",
                             (collection_id, user["id"]))
    row = await cur.fetchone()
    if row is None:
        raise ApiError(404, "not_found", "Collection not found")
    return row


async def owned_document(conn: Any, user: dict[str, Any], document_id: str) -> dict[str, Any]:
    try:
        uuid.UUID(document_id)
    except ValueError:
        raise ApiError(404, "not_found", "Document not found") from None
    cur = await conn.execute(f"SELECT {DOCUMENT_COLS}, object_key FROM documents WHERE id = %s AND owner_id = %s",
                             (document_id, user["id"]))
    row = await cur.fetchone()
    if row is None:
        raise ApiError(404, "not_found", "Document not found")
    return row


def public_doc(row: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if k != "object_key"}


# ---- collections --------------------------------------------------------------------------------------
@router.get("/collections")
async def list_collections(user: dict = Depends(current_user), deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        cur = await conn.execute(
            f"""SELECT {', '.join('c.' + c.strip() for c in COLLECTION_COLS.split(','))},
                       (SELECT count(*) FROM documents d WHERE d.collection_id = c.id) AS document_count
                  FROM collections c WHERE c.owner_id = %s ORDER BY c.name""", (user["id"],))
        return {"items": await cur.fetchall()}


@router.post("/collections", status_code=201)
async def create_collection(body: CollectionIn, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    settings = valid_settings(body.settings) or {"chunk_size": 800, "chunk_overlap": 100}
    async with deps.pool.connection() as conn:
        cur = await conn.execute(
            """INSERT INTO collections (owner_id, name, description, visibility, settings)
               VALUES (%s, %s, %s, %s::visibility, %s) ON CONFLICT (owner_id, name) DO NOTHING
               RETURNING """ + COLLECTION_COLS,
            (user["id"], body.name.strip(), body.description, body.visibility, Jsonb(settings)))
        row = await cur.fetchone()
    if row is None:
        raise ApiError(409, "conflict", "You already have a collection with that name")
    return row


@router.patch("/collections/{collection_id}")
async def patch_collection(collection_id: str, body: CollectionPatch, user: dict = Depends(current_user),
                           deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        current = await owned_collection(conn, user, collection_id)
        settings = valid_settings(body.settings) or current["settings"]
        try:
            cur = await conn.execute(
                f"""UPDATE collections SET name = COALESCE(%s, name), description = COALESCE(%s, description),
                        visibility = COALESCE(%s::visibility, visibility), settings = %s, updated_at = now()
                      WHERE id = %s AND owner_id = %s RETURNING {COLLECTION_COLS}""",
                (body.name and body.name.strip(), body.description, body.visibility, Jsonb(settings),
                 collection_id, user["id"]))
        except Exception as exc:  # unique (owner, name)
            if "unique" in str(exc).lower():
                raise ApiError(409, "conflict", "You already have a collection with that name") from exc
            raise
        return await cur.fetchone()  # type: ignore[return-value]


@router.delete("/collections/{collection_id}", status_code=204)
async def delete_collection(collection_id: str, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)) -> None:
    async with deps.pool.connection() as conn:
        await owned_collection(conn, user, collection_id)
        cur = await conn.execute("SELECT object_key FROM documents WHERE collection_id = %s", (collection_id,))
        keys = [r["object_key"] for r in await cur.fetchall()]
        await conn.execute("DELETE FROM collections WHERE id = %s AND owner_id = %s", (collection_id, user["id"]))
    await purge_objects(deps, keys)


async def purge_objects(deps: Deps, keys: list[str]) -> None:
    """Best effort: a storage hiccup must not undo a delete the user already saw succeed."""
    for key in keys:
        try:
            await get_store(deps).delete(key)
        except Exception:  # noqa: BLE001
            log.warning("could not delete object %s", key, exc_info=True)


# ---- documents ----------------------------------------------------------------------------------------
async def read_capped(file: UploadFile) -> bytes:
    """Read an upload in pieces so an oversized file is rejected without buffering all of it."""
    parts, size = [], 0
    while chunk := await file.read(1024 * 1024):
        size += len(chunk)
        if size > MAX_FILE_BYTES:
            raise ApiError(413, "payload_too_large", f"{file.filename}: files are limited to 50 MB")
        parts.append(chunk)
    return b"".join(parts)


@router.get("/collections/{collection_id}/documents")
async def list_documents(collection_id: str, status: str | None = Query(None), user: dict = Depends(current_user),
                         deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        await owned_collection(conn, user, collection_id)
        cur = await conn.execute(
            f"""SELECT {DOCUMENT_COLS} FROM documents WHERE collection_id = %s
                   AND (%s::text IS NULL OR status::text = %s) ORDER BY created_at DESC LIMIT 200""",
            (collection_id, status, status))
        return {"items": await cur.fetchall(), "next_cursor": None}


async def store_document(deps: Deps, user: dict[str, Any], collection_id: str, name: str, data: bytes,
                         content_type: str, metadata: dict[str, Any] | None = None) -> str | None:
    """Insert the row (sha256 dedupe), put the object, enqueue ingestion. Returns the id, or None for a duplicate."""
    digest = hashlib.sha256(data).digest()
    key = f"{user['id']}/{collection_id}/{uuid.uuid4()}/{name}"
    async with deps.pool.connection() as conn:
        cur = await conn.execute(
            """INSERT INTO documents (collection_id, owner_id, filename, mime_type, size_bytes, object_key,
                                      content_sha256, metadata)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (collection_id, content_sha256) DO NOTHING
               RETURNING id""",
            (collection_id, user["id"], name, content_type, len(data), key, digest, Jsonb(metadata or {})))
        row = await cur.fetchone()
    if row is None:
        return None
    doc_id = str(row["id"])
    try:
        await get_store(deps).put(key, data, content_type)
    except Exception:  # noqa: BLE001 - no object means no document: do not leave a row that can never ingest
        log.exception("object upload failed")
        async with deps.pool.connection() as conn:
            await conn.execute("DELETE FROM documents WHERE id = %s", (doc_id,))
        raise ApiError(503, "storage_unavailable", "File storage is unavailable. Try again shortly.") from None
    await deps.queue.enqueue("ingest_document", doc_id)
    return doc_id


@router.post("/collections/{collection_id}/documents", status_code=202)
async def upload_documents(collection_id: str, files: list[UploadFile] = File(...), user: dict = Depends(current_user),
                           deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    if len(files) > MAX_FILES_PER_REQUEST:
        raise ApiError(422, "validation_error", f"At most {MAX_FILES_PER_REQUEST} files per upload")
    async with deps.pool.connection() as conn:
        await owned_collection(conn, user, collection_id)
    items: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    for f in files:
        name = safe_name(f.filename or "file")
        if not name.lower().endswith(ALLOWED_SUFFIXES):
            skipped.append({"filename": name, "reason": "unsupported_type"})
            continue
        data = await read_capped(f)
        if not data:
            skipped.append({"filename": name, "reason": "empty"})
            continue
        doc_id = await store_document(deps, user, collection_id, name, data, f.content_type or "application/octet-stream")
        if doc_id is None:
            skipped.append({"filename": name, "reason": "duplicate"})
            continue
        items.append({"id": doc_id, "filename": name, "status": "queued"})
    return {"items": items, "skipped": skipped}


@router.get("/documents/{document_id}")
async def get_document(document_id: str, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        return public_doc(await owned_document(conn, user, document_id))


@router.get("/documents/{document_id}/chunks")
async def document_chunks(document_id: str, page: int = Query(1, ge=1), limit: int = Query(50, ge=1, le=200),
                          user: dict = Depends(current_user), deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        await owned_document(conn, user, document_id)
        cur = await conn.execute(
            """SELECT id, chunk_index, content, page_start, page_end, heading_path FROM document_chunks
                WHERE document_id = %s ORDER BY chunk_index LIMIT %s OFFSET %s""",
            (document_id, limit, (page - 1) * limit))
        return {"items": await cur.fetchall()}


class DocumentPatch(BaseModel):
    metadata: dict[str, Any]


@router.patch("/documents/{document_id}")
async def patch_document(document_id: str, body: DocumentPatch, user: dict = Depends(current_user),
                         deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        await owned_document(conn, user, document_id)
        cur = await conn.execute(
            f"UPDATE documents SET metadata = %s, updated_at = now() WHERE id = %s AND owner_id = %s RETURNING {DOCUMENT_COLS}",
            (Jsonb(body.metadata), document_id, user["id"]))
        return await cur.fetchone()  # type: ignore[return-value]


@router.post("/documents/{document_id}/reindex", status_code=202)
async def reindex_document(document_id: str, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)) -> dict[str, str]:
    async with deps.pool.connection() as conn:
        await owned_document(conn, user, document_id)
        await conn.execute("UPDATE documents SET status = 'queued', progress = 0, error = NULL, updated_at = now() WHERE id = %s",
                           (document_id,))
    await deps.queue.enqueue("ingest_document", document_id)
    return {"status": "queued"}


@router.delete("/documents/{document_id}", status_code=204)
async def delete_document(document_id: str, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)) -> None:
    async with deps.pool.connection() as conn:
        doc = await owned_document(conn, user, document_id)
        await conn.execute("DELETE FROM documents WHERE id = %s AND owner_id = %s", (document_id, user["id"]))
    await purge_objects(deps, [doc["object_key"]])


class UrlIn(BaseModel):
    url: str = Field(min_length=8, max_length=2000)
    metadata: dict[str, Any] | None = None


@router.post("/collections/{collection_id}/documents/url", status_code=202)
async def add_document_from_url(collection_id: str, body: UrlIn, user: dict = Depends(current_user),
                                deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    from app.ingest.urlfetch import fetch_public_url, filename_for

    async with deps.pool.connection() as conn:
        await owned_collection(conn, user, collection_id)
    resolver = deps.extras.get("url_resolver")
    kwargs: dict[str, Any] = {"resolver": resolver} if resolver else {}
    if "url_transport" in deps.extras:  # tests only
        kwargs["transport"] = deps.extras["url_transport"]
    data, content_type, final_url = await fetch_public_url(body.url.strip(), max_bytes=MAX_FILE_BYTES, **kwargs)
    name = filename_for(final_url, content_type, ALLOWED_SUFFIXES)
    if name is None:
        raise ApiError(422, "unsupported_type", "That URL is not a document type we can ingest")
    if not data:
        raise ApiError(422, "empty", "That URL returned no content")
    meta = {**(body.metadata or {}), "source_url": final_url}
    mime = content_type.split(";")[0].strip() or "application/octet-stream"
    doc_id = await store_document(deps, user, collection_id, safe_name(name), data, mime, meta)
    if doc_id is None:
        raise ApiError(409, "conflict", "That content is already in this collection")
    async with deps.pool.connection() as conn:
        return public_doc(await owned_document(conn, user, doc_id))


@router.get("/documents/{document_id}/file")
async def download_document(document_id: str, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)) -> Response:
    """Streamed through the API (not a presigned redirect: those would point at the internal storage host)."""
    async with deps.pool.connection() as conn:
        doc = await owned_document(conn, user, document_id)
    try:
        data = await get_store(deps).get(doc["object_key"])
    except Exception:  # noqa: BLE001
        log.exception("object download failed")
        raise ApiError(503, "storage_unavailable", "File storage is unavailable. Try again shortly.") from None
    # Always an attachment with a neutral type: an uploaded .html must never render inside our origin.
    return Response(content=data, media_type="application/octet-stream", headers={
        "Content-Disposition": f'attachment; filename="{doc["filename"]}"',  # filename was sanitized by safe_name
        "X-Content-Type-Options": "nosniff",
    })


# ---- scoping a chat run to collections ------------------------------------------------------------------
def as_uuids(values: Any) -> list[str]:
    out = []
    for v in values or []:
        try:
            out.append(str(uuid.UUID(str(v))))
        except ValueError:
            continue
    return out


async def allowed_collection_ids(conn: Any, user_id: Any, requested: Any, persona_id: Any = None) -> list[str]:
    """The collections a run may search: the requested ones plus the persona's pins, restricted to the caller's own.

    This is the only place the tool token's `cols` claim is decided. Client-supplied ids are never trusted.
    """
    wanted = as_uuids(requested)
    cur = await conn.execute(
        """SELECT c.id FROM collections c WHERE c.owner_id = %(uid)s AND (c.id = ANY(%(ids)s::uuid[])
               OR c.id IN (SELECT pc.collection_id FROM persona_collections pc WHERE pc.persona_id = %(pid)s))""",
        {"uid": user_id, "ids": wanted, "pid": persona_id})
    return sorted(str(r["id"]) for r in await cur.fetchall())


class PersonaCollectionsIn(BaseModel):
    collection_ids: list[uuid.UUID] = Field(max_length=50)


async def owned_persona(conn: Any, user: dict[str, Any], persona_id: str) -> None:
    try:
        uuid.UUID(persona_id)
    except ValueError:
        raise ApiError(404, "not_found", "Persona not found") from None
    cur = await conn.execute("SELECT 1 FROM personas WHERE id = %s AND owner_id = %s", (persona_id, user["id"]))
    if await cur.fetchone() is None:
        raise ApiError(404, "not_found", "Persona not found")


@router.get("/personas/{persona_id}/collections")
async def get_persona_collections(persona_id: str, user: dict = Depends(current_user),
                                  deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        await owned_persona(conn, user, persona_id)
        cur = await conn.execute("SELECT collection_id FROM persona_collections WHERE persona_id = %s", (persona_id,))
        return {"collection_ids": sorted(str(r["collection_id"]) for r in await cur.fetchall())}


@router.put("/personas/{persona_id}/collections")
async def put_persona_collections(persona_id: str, body: PersonaCollectionsIn, user: dict = Depends(current_user),
                                  deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    async with deps.pool.connection() as conn, conn.transaction():
        await owned_persona(conn, user, persona_id)
        ids = await allowed_collection_ids(conn, user["id"], [str(i) for i in body.collection_ids])
        if len(ids) != len(set(body.collection_ids)):  # reject rather than silently drop someone else's id
            raise ApiError(403, "forbidden", "You can only pin your own collections")
        await conn.execute("DELETE FROM persona_collections WHERE persona_id = %s", (persona_id,))
        for cid in ids:
            await conn.execute("INSERT INTO persona_collections (persona_id, collection_id) VALUES (%s, %s)",
                               (persona_id, cid))
    return {"collection_ids": ids}
