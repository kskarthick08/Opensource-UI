"""Object-storage helpers shared by uploads, artifacts and voice (doc 05, 5.6).

Keys always start with the owner's user id (`<user_id>/<area>/...`), the same rule `app.artifacts.key_belongs_to`
enforces, so ownership can be checked from the key alone. MIME types are sniffed from magic bytes, never trusted from
the client.
"""
from __future__ import annotations

import hashlib
import re
import uuid
from typing import Any

IMAGE_MIMES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
AUDIO_MIMES = {"audio/webm", "audio/ogg", "audio/wav", "audio/mpeg", "audio/mp4"}
OFFICE_SUFFIXES = (".docx", ".pptx", ".xlsx")
CODE_SUFFIXES = (".py", ".js", ".ts", ".tsx", ".jsx", ".json", ".yaml", ".yml", ".toml", ".sql", ".sh", ".java",
                 ".go", ".rs", ".c", ".cpp", ".h", ".css", ".html", ".md", ".txt", ".csv")


def safe_filename(name: str, default: str = "file") -> str:
    """No path separators, control characters or quotes; bounded length."""
    base = re.sub(r"[^A-Za-z0-9._ -]", "_", name.replace("\\", "/").rsplit("/", 1)[-1]).strip(" .")
    return (base or default)[:150]


def user_key(user_id: Any, area: str, *parts: str) -> str:
    """`<user_id>/<area>/<parts...>` with every part sanitised."""
    return "/".join([str(user_id), area, *[safe_filename(p) for p in parts]])


def new_upload_key(user_id: Any, filename: str) -> tuple[str, str]:
    upload_id = str(uuid.uuid4())
    return upload_id, user_key(user_id, "uploads", upload_id, filename)


def sniff_mime(data: bytes, filename: str = "") -> str | None:
    """MIME from magic bytes. None when the content is not an allowed upload type."""
    head = data[:16]
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if head[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    if head[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "audio/wav"
    if head.startswith(b"OggS"):
        return "audio/ogg"
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "audio/webm"
    if head.startswith(b"ID3") or head[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "audio/mpeg"
    if data[4:8] == b"ftyp":
        return "audio/mp4"
    if head.startswith(b"PK\x03\x04") and filename.lower().endswith(OFFICE_SUFFIXES):
        return "application/zip+office"
    sample = data[:4096]
    try:
        text = sample.decode("utf-8")
    except UnicodeDecodeError as exc:
        if exc.start < len(sample) - 4:  # a multi-byte character cut at the sample edge is fine, anything else is not
            return None
        text = sample[: exc.start].decode("utf-8")
    # Real text has no control characters besides tab, newline and carriage return: binary formats (zip, exe) do.
    if any(ord(ch) < 32 and ch not in "\t\n\r" for ch in text):
        return None
    return "text/plain"


def kind_of(mime: str, filename: str = "") -> str:
    """UI kind for an attachment: image | pdf | audio | code | doc."""
    if mime in IMAGE_MIMES:
        return "image"
    if mime == "application/pdf":
        return "pdf"
    if mime.startswith("audio/"):
        return "audio"
    if mime == "text/plain":
        return "code" if filename.lower().endswith(CODE_SUFFIXES) else "doc"
    return "doc"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def tts_cache_key(user_id: Any, text: str, voice: str, speed: float) -> str:
    """Cache key for synthesized speech: identical text, voice and speed share one object per user."""
    return user_key(user_id, "tts", f"{sha256(f'{text}|{voice}|{speed}'.encode())}.mp3")
