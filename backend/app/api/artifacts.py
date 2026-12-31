"""Artifact endpoints (doc 05, 5.11). Artifacts live in `messages.artifacts`; access is through a thread the caller owns.

Version 1 is the record the model produced (inline `content` or an `object_key`). User edits are appended to the
record's `versions` list: inline up to 64 KB, in object storage above that. Bytes are never rendered at the app origin:
always `attachment`, `nosniff`, and a locked-down CSP. Only a few raster image types keep their real content type.
"""
from __future__ import annotations

import logging
import re
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from app.api.knowledge import get_store
from app.core.deps import Deps, current_user, get_deps, rate_limit
from app.core.errors import ApiError
from app.services.storage import user_key

log = logging.getLogger("moa.artifacts.api")
router = APIRouter()
SAFE_INLINE_TYPES = {"image/png", "image/jpeg", "image/gif"}
TEXT_TYPES = {"html", "react", "svg", "mermaid", "markdown", "code", "text", "csv", "python-output"}
INLINE_LIMIT = 64 * 1024
MAX_VERSIONS = 50
MAX_EDIT_BYTES = 1024 * 1024


async def find_artifact(conn: Any, user_id: Any, artifact_id: str, *, lock: bool = False
                        ) -> tuple[dict[str, Any], str, list[dict[str, Any]]]:
    """(artifact, message_id, all artifacts of that message). 404 when it is not in one of the caller's threads."""
    try:
        uuid.UUID(artifact_id)
    except ValueError:
        raise ApiError(404, "not_found", "Artifact not found") from None
    cur = await conn.execute(
        """SELECT m.id, m.artifacts FROM messages m JOIN threads t ON t.id = m.thread_id
            WHERE t.user_id = %s AND t.deleted_at IS NULL
              AND m.artifacts @> jsonb_build_array(jsonb_build_object('id', %s::text))""" + (" FOR UPDATE OF m" if lock else ""),
        (user_id, artifact_id))
    row = await cur.fetchone()
    if row is None:
        raise ApiError(404, "not_found", "Artifact not found")
    art = next((a for a in row["artifacts"] if a.get("id") == artifact_id), None)
    if art is None:
        raise ApiError(404, "not_found", "Artifact not found")
    return art, str(row["id"]), row["artifacts"]


def all_versions(art: dict[str, Any]) -> list[dict[str, Any]]:
    base = {"version": 1, "source": "model", "created_at": art.get("created_at"),
            "content": art.get("content"), "object_key": art.get("object_key")}
    return [base, *(art.get("versions") or [])]


def is_text(art: dict[str, Any]) -> bool:
    return art.get("type") in TEXT_TYPES or art.get("content") is not None


def pick_version(art: dict[str, Any], n: int | None) -> dict[str, Any]:
    versions = all_versions(art)
    if n is None:
        return versions[-1]
    found = next((v for v in versions if v["version"] == n), None)
    if found is None:
        raise ApiError(404, "not_found", "Version not found")
    return found


async def version_bytes(deps: Deps, version: dict[str, Any]) -> bytes:
    if version.get("content") is not None:
        return str(version["content"]).encode()
    if version.get("object_key"):
        try:
            return await get_store(deps).get(version["object_key"])
        except Exception:  # noqa: BLE001
            log.exception("artifact storage read failed")
            raise ApiError(503, "storage_unavailable", "File storage is unavailable. Try again shortly.") from None
    raise ApiError(404, "not_found", "Artifact has no stored content")


def public_version(v: dict[str, Any]) -> dict[str, Any]:
    return {"version": v["version"], "source": v.get("source", "model"), "created_at": v.get("created_at")}


@router.get("/artifacts/{artifact_id}")
async def get_artifact(artifact_id: str, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        art, message_id, _ = await find_artifact(conn, user["id"], artifact_id)
    return {"id": art["id"], "message_id": message_id, "type": art.get("type"), "title": art.get("title"),
            "language": art.get("language"), "mime": art.get("mime"),
            "versions": [public_version(v) for v in all_versions(art)]}


@router.get("/artifacts/{artifact_id}/versions/{n}")
async def get_version(artifact_id: str, n: int, user: dict = Depends(current_user),
                      deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        art, _, _ = await find_artifact(conn, user["id"], artifact_id)
    if not is_text(art):
        raise ApiError(415, "not_text", "This artifact is a file: use the download endpoint")
    version = pick_version(art, n)
    return {"content": (await version_bytes(deps, version)).decode("utf-8", errors="replace"),
            **public_version(version)}


class VersionIn(BaseModel):
    content: str = Field(max_length=MAX_EDIT_BYTES)
    source: Literal["user"] = "user"


@router.post("/artifacts/{artifact_id}/versions", status_code=201, dependencies=[Depends(rate_limit("artifact_edit", 60))])
async def add_version(artifact_id: str, body: VersionIn, user: dict = Depends(current_user),
                      deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    raw = body.content.encode()
    if len(raw) > MAX_EDIT_BYTES:
        raise ApiError(413, "payload_too_large", "Edits are limited to 1 MB")
    async with deps.pool.connection() as conn, conn.transaction():
        art, message_id, arts = await find_artifact(conn, user["id"], artifact_id, lock=True)
        if not is_text(art):
            raise ApiError(422, "validation_error", "Only text artifacts can be edited")
        versions = list(art.get("versions") or [])
        if len(versions) + 1 >= MAX_VERSIONS:
            raise ApiError(409, "conflict", "This artifact has reached its version limit")
        number = all_versions(art)[-1]["version"] + 1
        entry: dict[str, Any] = {"version": number, "source": "user",
                                 "created_at": datetime.now(UTC).isoformat(timespec="seconds")}
        if len(raw) <= INLINE_LIMIT:
            entry["content"] = body.content
        else:
            key = user_key(user["id"], "artifacts", artifact_id, f"v{number}.txt")
            try:
                await get_store(deps).put(key, raw, "text/plain")
            except Exception:  # noqa: BLE001
                log.exception("artifact storage write failed")
                raise ApiError(503, "storage_unavailable", "File storage is unavailable. Try again shortly.") from None
            entry["object_key"] = key
        updated = [{**art, "versions": [*versions, entry]} if a.get("id") == artifact_id else a for a in arts]
        await conn.execute("UPDATE messages SET artifacts = %s, updated_at = now() WHERE id = %s",
                           (Jsonb(updated), message_id))
    return {"version": number}


@router.get("/artifacts/{artifact_id}/download")
async def download_artifact(artifact_id: str, version: int | None = Query(None, ge=1),
                            user: dict = Depends(current_user), deps: Deps = Depends(get_deps)) -> Response:
    async with deps.pool.connection() as conn:
        art, _, _ = await find_artifact(conn, user["id"], artifact_id)
    chosen = pick_version(art, version)
    data = await version_bytes(deps, chosen)
    # Only the original raster image keeps its type; edited text and everything else is an opaque download.
    mime = art.get("mime") if chosen["version"] == 1 and art.get("mime") in SAFE_INLINE_TYPES else "application/octet-stream"
    filename = re.sub(r'[^A-Za-z0-9._ -]', "_", str(art.get("title") or "artifact"))[:150]
    return Response(content=data, media_type=mime, headers={
        "Content-Disposition": f'attachment; filename="{filename}"',
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "Cache-Control": "private, max-age=300",
    })
