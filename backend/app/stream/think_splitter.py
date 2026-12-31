"""Stateful splitter for inline <think>...</think> reasoning (doc 03, 3.9).

A tag can arrive split across chunks ("</thi" + "nk>"), so a tail that could be the start of a tag is held back.
"""
from __future__ import annotations


class ThinkSplitter:
    OPEN, CLOSE = "<think>", "</think>"

    def __init__(self) -> None:
        self.in_think = False
        self.buf = ""

    def feed(self, text: str) -> list[tuple[str, str]]:
        """Return [(kind, text)] where kind is 'thinking' or 'token'."""
        self.buf += text
        out: list[tuple[str, str]] = []
        while True:
            tag = self.CLOSE if self.in_think else self.OPEN
            i = self.buf.find(tag)
            if i >= 0:
                if i:
                    out.append(("thinking" if self.in_think else "token", self.buf[:i]))
                self.buf = self.buf[i + len(tag) :]
                self.in_think = not self.in_think
                continue
            keep = next(
                (k for k in range(min(len(tag) - 1, len(self.buf)), 0, -1) if tag.startswith(self.buf[-k:])),
                0,
            )
            ready, self.buf = self.buf[: len(self.buf) - keep], self.buf[len(self.buf) - keep :]
            if ready:
                out.append(("thinking" if self.in_think else "token", ready))
            return out

    def flush(self) -> list[tuple[str, str]]:
        rest, self.buf = self.buf, ""
        return [("thinking" if self.in_think else "token", rest)] if rest else []
