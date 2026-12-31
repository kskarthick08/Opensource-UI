"""Run-scoped citation registry (doc 03, 3.6).

Assigns run-wide `[n]` numbers, deduplicates sources, rewrites per-call `[S#]` markers and strips
hallucinated `[n]` markers from the final answer.
"""
from __future__ import annotations

import re
from typing import Any

_S_MARKER = re.compile(r"\[S(\d+)\]")
_N_MARKER = re.compile(r"\[(\d+)\]")
_FENCE = re.compile(r"(```.*?```|`[^`\n]*`)", re.DOTALL)


class CitationRegistry:
    def __init__(self) -> None:
        self._by_key: dict[tuple[str, str], dict[str, Any]] = {}
        self._items: list[dict[str, Any]] = []

    @property
    def items(self) -> list[dict[str, Any]]:
        return list(self._items)

    def register(
        self,
        *,
        kind: str,
        title: str = "",
        url: str | None = None,
        doc_id: str | None = None,
        chunk_id: str | None = None,
        page: int | None = None,
        snippet: str = "",
    ) -> dict[str, Any]:
        """Return the citation for this source, creating it with the next number if new."""
        ident = url or chunk_id or f"{doc_id}:{page}:{title}"
        key = (kind, str(ident))
        existing = self._by_key.get(key)
        if existing:
            return existing
        cite = {
            "n": len(self._items) + 1,
            "kind": kind,
            "title": title,
            "url": url,
            "doc_id": doc_id,
            "chunk_id": chunk_id,
            "page": page,
            "snippet": snippet,
        }
        self._by_key[key] = cite
        self._items.append(cite)
        return cite

    def valid_numbers(self) -> set[int]:
        return {c["n"] for c in self._items}


def remap_markers(text: str, mapping: dict[int, int]) -> str:
    """Rewrite per-call [S1] markers to run-wide [n]. Unknown markers are left untouched."""

    def sub(m: re.Match[str]) -> str:
        n = mapping.get(int(m.group(1)))
        return f"[{n}]" if n is not None else m.group(0)

    return _S_MARKER.sub(sub, text)


def strip_unregistered(text: str, valid: set[int]) -> str:
    """Remove [n] markers with no registered citation. Code spans and fences are left alone."""
    parts = _FENCE.split(text)
    for i in range(0, len(parts), 2):  # even indexes are outside code
        parts[i] = _N_MARKER.sub(lambda m: m.group(0) if int(m.group(1)) in valid else "", parts[i])
    return "".join(parts)
