"""Result envelope returned by every built-in MCP tool (doc 03, 3.2).

The backend parses it to build citations and artifacts without knowing each tool.
"""
from __future__ import annotations

from typing import Literal, TypedDict


class Source(TypedDict, total=False):
    kind: Literal["web", "rag"]
    title: str
    url: str
    doc_id: str
    chunk_id: str
    page: int
    snippet: str


class FileOut(TypedDict):
    name: str
    mime: str
    object_key: str  # already uploaded to MinIO by the server


class Envelope(TypedDict, total=False):
    text: str  # what the model reads, with [S1], [S2] placeholders matching `sources` order
    sources: list[Source]  # backend assigns the final [n] numbers (run-wide, deduplicated)
    files: list[FileOut]  # becomes `artifact` events
    summary: str  # short line for the UI trace
