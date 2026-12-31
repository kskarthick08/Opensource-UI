"""Chat attachments (doc 05, 5.6): upload first, reference by `upload_id` when sending the message.

MIME is sniffed from magic bytes, images are re-encoded (EXIF and active content stripped), and every object lives under
the owner's key prefix. Files are served through the API as attachments (no presigned URLs in this deployment).
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import APIRouter, Depends, File, Response, UploadFile

from app.api.knowledge import get_store
from app.artifacts import key_belongs_to
from app.core.deps import Deps, current_user, get_deps, rate_limit
from app.core.errors import ApiError
from app.services.images import InvalidImage, reencode_image
from app.services.storage import IMAGE_MIMES, kind_of, new_upload_key, safe_filename, sniff_mime

log = logging.getLogger("moa.uploads")
router = APIRouter()
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
ALLOWED_PREFIXES = ("image/", "audio/", "text/", "application/pdf", "application/zip+office")


def upload_json(row: dict[str, Any]) -> dict[str, Any]:
    return {"upload_id": str(row["id"]), "name": row["name"], "mime": row["mime"], "size": row["size_bytes"],
            "kind": row["kind"], "url": f"/api/files/{row['object_key']}"}


@router.post("/uploads", status_code=201, dependencies=[Depends(rate_limit("uploads", 20))])
async def upload(file: UploadFile = File(...), user: dict = Depends(current_user),
                 deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise ApiError(413, "payload_too_large", "Files are limited to 25 MB")
    if not data:
        raise ApiError(422, "validation_error", "The file is empty")
    name = safe_filename(file.filename or "file")
    mime = sniff_mime(data, name)
    if mime is None or not mime.startswith(ALLOWED_PREFIXES):
        raise ApiError(422, "validation_error", "That file type is not supported")
    if mime in IMAGE_MIMES:
        try:
            data, mime = reencode_image(data)
        except InvalidImage as exc:
            raise ApiError(422, "validation_error", str(exc)) from exc
    upload_id, key = new_upload_key(user["id"], name)
    try:
        await get_store(deps).put(key, data, mime)
    except Exception:  # noqa: BLE001
        log.exception("upload to object storage failed")
        raise ApiError(503, "storage_unavailable", "File storage is unavailable. Try again shortly.") from None
    async with deps.pool.connection() as conn:
        cur = await conn.execute(
            """INSERT INTO uploads (id, user_id, object_key, name, mime, size_bytes, kind)
               VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING *""",
            (upload_id, user["id"], key, name, mime, len(data), kind_of(mime, name)))
        row = await cur.fetchone()
    return upload_json(row)


@router.delete("/uploads/{upload_id}", status_code=204)
async def delete_upload(upload_id: str, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)) -> Response:
    try:
        upload_uuid = str(uuid.UUID(upload_id))
    except ValueError:
        raise ApiError(404, "not_found", "Upload not found") from None
    async with deps.pool.connection() as conn:
        cur = await conn.execute(
            "DELETE FROM uploads WHERE id = %s::uuid AND user_id = %s AND attached_at IS NULL RETURNING object_key",
            (upload_uuid, user["id"]))
        row = await cur.fetchone()
    if row is None:
        raise ApiError(404, "not_found", "Upload not found or already attached")
    try:
        await get_store(deps).delete(row["object_key"])
    except Exception:  # noqa: BLE001 - the worker's cleanup removes stragglers
        log.warning("could not delete upload object")
    return Response(status_code=204)


@router.get("/files/{object_key:path}")
async def get_file(object_key: str, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)) -> Response:
    if not key_belongs_to(str(user["id"]), object_key):
        raise ApiError(404, "not_found", "File not found")  # same answer for "missing" and "not yours"
    async with deps.pool.connection() as conn:
        cur = await conn.execute("SELECT name, mime FROM uploads WHERE object_key = %s AND user_id = %s",
                                 (object_key, user["id"]))
        row = await cur.fetchone()
    if row is None:
        raise ApiError(404, "not_found", "File not found")
    try:
        data = await get_store(deps).get(object_key)
    except Exception:  # noqa: BLE001
        raise ApiError(503, "storage_unavailable", "File storage is unavailable. Try again shortly.") from None
    mime = row["mime"] if row["mime"] in IMAGE_MIMES else "application/octet-stream"
    return Response(content=data, media_type=mime, headers={
        "Content-Disposition": f'attachment; filename="{safe_filename(row["name"])}"',
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "Cache-Control": "private, max-age=300",
    })
