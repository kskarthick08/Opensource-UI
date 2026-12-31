"""Per-run outbox: backpressure without losing text (doc 03, 3.9).

The graph must never block on a slow client. Consecutive `token` or `thinking` events are merged, so a slow
client costs memory proportional to the text produced and receives fewer, larger deltas.
"""
from __future__ import annotations

import asyncio
from collections import deque
from typing import Any

PING: Any = object()
COALESCE = {"token", "thinking"}


class Outbox:
    def __init__(self) -> None:
        self._q: deque[tuple[str, dict[str, Any]]] = deque()
        self._wake = asyncio.Event()
        self.closed = False

    def put(self, kind: str, data: dict[str, Any]) -> None:
        if self._q and kind in COALESCE and self._q[-1][0] == kind:
            self._q[-1][1]["t"] += data["t"]
        else:
            self._q.append((kind, dict(data)))
        self._wake.set()

    def close(self) -> None:
        self.closed = True
        self._wake.set()

    def __len__(self) -> int:
        return len(self._q)

    async def get(self, ping_every: float = 15.0) -> Any:
        """Return (kind, data), PING after `ping_every` idle seconds, or None once closed and drained."""
        while not self._q:  # no await between the check and clear(), so no lost wakeup
            if self.closed:
                return None
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), ping_every)
            except TimeoutError:
                return PING
        return self._q.popleft()
