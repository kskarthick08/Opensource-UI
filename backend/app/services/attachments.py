"""Turn uploaded files into message attachments and into LLM context (doc 05, 5.6).

`resolve_attachments` runs inside the send-message transaction: it checks that every referenced upload belongs to the
caller and is still unattached, then marks it attached so the cleanup job never deletes it.
`attach_media` runs after the history is loaded and adds `media_parts` to user rows: images as data URLs (vision
models only) and text files inlined inside an untrusted block.
"""
from __future__ import annotations

import base64
import logging
import uuid
from typing import Any

from app.core.errors import ApiError

log = logging.getLogger("moa.attachments")

MAX_ATTACHMENTS = 10
MAX_IMAGES_IN_CONTEXT = 4  # most recent ones only: bounds request size on long conversations
MAX_INLINE_TEXT = 20_000


async def resolve_attachments(conn: Any, user_id: Any, refs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Attachment records for `[{upload_id}]`. 422 for unknown, foreign or already attached uploads."""
    if not refs:
        return []
    if len(refs) > MAX_ATTACHMENTS:
        raise ApiError(422, "validation_error", f"At most {MAX_ATTACHMENTS} attachments per message")
    out: list[dict[str, Any]] = []
    for ref in refs:
        try:  # validated here, not by a failing SQL cast: a DB error would abort the caller's transaction
            upload_id = str(uuid.UUID(str(ref.get("upload_id", ""))))
        except ValueError:
            raise ApiError(422, "validation_error", "Unknown attachment") from None
        cur = await conn.execute(
            """UPDATE uploads SET attached_at = now()
                WHERE id = %s::uuid AND user_id = %s AND attached_at IS NULL
            RETURNING object_key, name, mime, size_bytes, kind""", (upload_id, user_id))
        row = await cur.fetchone()
        if row is None:
            raise ApiError(422, "validation_error", "Unknown or already used attachment")
        out.append({"object_key": row["object_key"], "mime": row["mime"], "name": row["name"],
                    "size": row["size_bytes"], "kind": row["kind"]})
    return out


def has_images(attachments: list[dict[str, Any]]) -> bool:
    return any(a.get("kind") == "image" for a in attachments)


def check_vision(attachments: list[dict[str, Any]], model_row: dict[str, Any] | None) -> None:
    """422 model_lacks_capability when images are attached to a model that cannot see them."""
    if has_images(attachments) and model_row is not None and not model_row.get("supports_vision"):
        raise ApiError(422, "model_lacks_capability", "The selected model cannot read images")


async def attach_media(rows: list[dict[str, Any]], store: Any, *, vision: bool) -> None:
    """Add `media_parts` (LangChain content parts) to user rows that carry attachments. Never raises."""
    budget = MAX_IMAGES_IN_CONTEXT
    for row in reversed(rows):  # newest first, so the image budget goes to the most recent messages
        if row.get("role") != "user":
            continue
        parts: list[dict[str, Any]] = []
        for att in row.get("attachments") or []:
            try:
                if att.get("kind") == "image" and vision and budget > 0:
                    data = await store.get(att["object_key"])
                    b64 = base64.b64encode(data).decode()
                    parts.append({"type": "image_url", "image_url": {"url": f"data:{att['mime']};base64,{b64}"}})
                    budget -= 1
                elif att.get("mime") == "text/plain":
                    text = (await store.get(att["object_key"])).decode("utf-8", errors="replace")[:MAX_INLINE_TEXT]
                    name = str(att.get("name", "file")).replace('"', "'")
                    parts.append({"type": "text", "text":
                                  f'<attached_file name="{name}" untrusted="true">\n{text}\n</attached_file>'})
            except Exception:  # noqa: BLE001 - a missing object must not fail the turn
                log.warning("could not load attachment for context", exc_info=True)
        if parts:
            row["media_parts"] = parts
