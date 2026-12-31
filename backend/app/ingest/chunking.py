"""Structure-aware chunking for ingestion (roadmap phase 4).

Input is a list of parsed blocks (from Docling for rich files, or `parse_plain` for text and markdown).
Rules: tables and code are atomic (never split), prose is packed up to a token budget with a small overlap,
every chunk keeps its heading path and page range, and the heading path is prepended to the text that is
embedded (`embed_text`) while the raw text is what gets cited.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

DEFAULT_CHUNK_TOKENS = 800
DEFAULT_OVERLAP_TOKENS = 100


@dataclass
class Block:
    text: str
    kind: str = "text"  # text | table | code
    page: int | None = None
    heading_path: list[str] = field(default_factory=list)


@dataclass
class Chunk:
    index: int
    content: str
    token_count: int
    page_start: int | None
    page_end: int | None
    heading_path: list[str]

    @property
    def embed_text(self) -> str:
        head = " > ".join(self.heading_path)
        return f"{head}\n\n{self.content}" if head else self.content


def estimate_tokens(text: str) -> int:
    """Cheap, model-free estimate (about 4 characters per token). Good enough for packing decisions."""
    return max(1, (len(text) + 3) // 4)


HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
FENCE = re.compile(r"^```")


def parse_plain(text: str) -> list[Block]:
    """Split markdown or plain text into blocks, tracking the heading path and keeping code fences whole."""
    blocks: list[Block] = []
    path: list[str] = []
    para: list[str] = []
    code: list[str] | None = None

    def flush() -> None:
        if para:
            body = "\n".join(para).strip()
            if body:
                blocks.append(Block(body, "text", None, list(path)))
            para.clear()

    for line in text.splitlines():
        if code is not None:
            code.append(line)
            if FENCE.match(line):
                blocks.append(Block("\n".join(code), "code", None, list(path)))
                code = None
            continue
        if FENCE.match(line):
            flush()
            code = [line]
        elif m := HEADING.match(line):
            flush()
            level = len(m.group(1))
            path = [*path[: level - 1], m.group(2)]
        elif not line.strip():
            flush()
        else:
            para.append(line)
    if code:  # unterminated fence: keep it as code rather than losing it
        blocks.append(Block("\n".join(code), "code", None, list(path)))
    flush()
    return blocks


def split_oversized(text: str, budget: int) -> list[str]:
    """Break one over-budget paragraph on sentence boundaries, falling back to a hard cut."""
    sentences = re.split(r"(?<=[.!?])\s+", text)
    parts, cur = [], ""
    for s in sentences:
        while estimate_tokens(s) > budget:  # a single sentence longer than the budget
            cut = budget * 4
            if cur:
                parts.append(cur)
                cur = ""
            parts.append(s[:cut])
            s = s[cut:]
        if cur and estimate_tokens(cur + " " + s) > budget:
            parts.append(cur)
            cur = s
        else:
            cur = f"{cur} {s}".strip()
    if cur:
        parts.append(cur)
    return parts


def tail_overlap(text: str, overlap_tokens: int) -> str:
    """The last ~overlap_tokens of `text`, cut at a word boundary."""
    if overlap_tokens <= 0:
        return ""
    tail = text[-overlap_tokens * 4:]
    return tail[tail.find(" ") + 1:] if " " in tail and len(tail) < len(text) else tail


def chunk_blocks(
    blocks: list[Block], max_tokens: int = DEFAULT_CHUNK_TOKENS, overlap_tokens: int = DEFAULT_OVERLAP_TOKENS
) -> list[Chunk]:
    overlap_tokens = min(overlap_tokens, max_tokens // 4)
    chunks: list[Chunk] = []
    buf: list[str] = []
    buf_pages: list[int] = []
    buf_path: list[str] = []
    carry = ""

    def emit(text: str, pages: list[int], path: list[str]) -> None:
        text = text.strip()
        if not text:
            return
        chunks.append(Chunk(len(chunks), text, estimate_tokens(text), min(pages, default=None),
                            max(pages, default=None), list(path)))

    def flush() -> None:
        nonlocal carry
        if buf:
            body = "\n\n".join(buf)
            emit((carry + " " + body) if carry else body, buf_pages, buf_path)
            carry = tail_overlap(body, overlap_tokens)
            buf.clear()
            buf_pages.clear()

    for b in blocks:
        if not b.text.strip():
            continue
        if buf and b.heading_path != buf_path:  # never mix sections in one chunk
            flush()
            carry = ""
        if b.kind in ("table", "code"):
            flush()
            emit(b.text, [b.page] if b.page else [], b.heading_path)  # atomic, even when over budget
            carry = ""
            continue
        pieces = split_oversized(b.text, max_tokens) if estimate_tokens(b.text) > max_tokens else [b.text]
        for piece in pieces:
            used = sum(estimate_tokens(x) for x in buf) + estimate_tokens(carry)
            if buf and used + estimate_tokens(piece) > max_tokens:
                flush()
            buf.append(piece)
            buf_path[:] = b.heading_path
            if b.page:
                buf_pages.append(b.page)
    flush()
    return chunks
