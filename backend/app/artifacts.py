"""Turns files returned by built-in tools into `artifact` events (doc 05, 5.11).

The sandbox server uploads plots and files to object storage and returns their keys. This service validates each key
(it must live under the calling user's prefix), classifies the file and builds the artifact record that is streamed to
the client and stored in `messages.artifacts`.
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

log = logging.getLogger("moa.artifacts")

TYPE_BY_MIME = {
    "image/png": "image", "image/jpeg": "image", "image/gif": "image", "image/svg+xml": "svg",
    "text/csv": "csv", "application/json": "text", "text/plain": "text", "application/pdf": "pdf",
}


def artifact_type(mime: str) -> str:
    return TYPE_BY_MIME.get(mime.split(";")[0].strip().lower(), "file")


def key_belongs_to(user_id: str, object_key: str) -> bool:
    """Keys are `<user_id>/...`. Anything else (another user's prefix, traversal, absolute paths) is refused."""
    parts = object_key.split("/")
    return (
        len(parts) >= 3 and parts[0] == user_id and all(p not in ("", ".", "..") for p in parts)
        and "\\" not in object_key
    )


class ArtifactService:
    def __init__(self, user_id: str) -> None:
        self.user_id = str(user_id)

    async def from_file(self, f: dict[str, Any], *, message_id: str) -> dict[str, Any] | None:
        """Artifact record for one tool-produced file, or None when the key is not the caller's own."""
        key = str(f.get("object_key", ""))
        if not key_belongs_to(self.user_id, key):
            log.warning("refused artifact with foreign object key message_id=%s", message_id)
            return None
        mime = str(f.get("mime") or "application/octet-stream")
        name = str(f.get("name") or "file")[:150]
        return {
            "id": str(uuid.uuid4()), "message_id": message_id, "type": artifact_type(mime), "title": name,
            "mime": mime, "version": 1, "object_key": key,
        }
