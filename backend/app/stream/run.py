"""A single graph run decoupled from the HTTP request (doc 03, 3.10 and 3.11).

The run task executes the graph and feeds the outbox. A pump task numbers events, appends them to a capped
replay log and wakes subscribers. The POST stream and the GET reattach are both readers of that log, so a
dropped client can resume from `last_event_id` without a second code path.
"""
from __future__ import annotations

import asyncio
import json
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from app.stream.accumulator import RunAccumulator
from app.stream.outbox import PING, Outbox

REPLAY_CAP = 500
LINGER_S = 600  # keep a finished run reachable for late reattach


def sse(seq: int, kind: str, data: dict[str, Any]) -> str:
    return f"id: {seq}\nevent: {kind}\ndata: {json.dumps(data, separators=(',', ':'), default=str)}\n\n"


class Run:
    def __init__(self, message_id: str, user_id: str, replay_cap: int = REPLAY_CAP, bus: Any = None) -> None:
        self.message_id, self.user_id = str(message_id), str(user_id)
        self.bus = bus  # optional app.services.bus: mirrors the replay log so other replicas can serve a reattach
        self.out, self.acc = Outbox(), RunAccumulator()
        self.cancel_event = asyncio.Event()  # cooperative: nodes check it between steps
        self.task: asyncio.Task[Any] | None = None
        self.pump_task: asyncio.Task[Any] | None = None
        self.attached = 0
        self.finished = False
        self.closed = False  # pump finished, the log is complete
        self.status = "streaming"
        self.finish_reason: str | None = None
        self.error: dict[str, Any] | None = None
        self.active_leaf_id: str | None = None
        self.thread_id: str = ""
        self.ctx: Any = None  # RunContext, set by the runner
        self.error_payload: dict[str, Any] | None = None
        self.seq = 0
        self.log: deque[tuple[int, str, dict[str, Any]]] = deque(maxlen=replay_cap)
        self._cond = asyncio.Condition()
        self._finished_evt = asyncio.Event()
        self._grace: asyncio.TimerHandle | None = None

    # ---- lifecycle ------------------------------------------------------------
    def finish(self, status: str, finish_reason: str | None, error: dict[str, Any] | None = None) -> None:
        self.status, self.finish_reason, self.error = status, finish_reason, error
        self.finished = True
        self._finished_evt.set()
        self.out.close()  # idempotent: unblocks the pump even if map_events never ran

    def terminal(self) -> tuple[str, dict[str, Any]] | None:
        """The closing event. None when the client already left (aborted) or the run is paused (interrupt)."""
        if self.status == "complete":
            return "done", {
                "finish_reason": self.finish_reason or "stop",
                "usage": self.acc.snapshot()["usage"],
                "active_leaf_id": self.active_leaf_id,
            }
        if self.status == "error":
            return "error", self.error or {"code": "internal", "message": "Run failed", "retryable": False}
        return None

    # ---- pump -------------------------------------------------------------------
    async def _append(self, kind: str, data: dict[str, Any]) -> None:
        async with self._cond:
            self.seq += 1
            seq = self.seq
            payload = {"v": 1, "seq": seq, "message_id": self.message_id, **data}
            self.log.append((seq, kind, payload))
            self._cond.notify_all()
        if self.bus is not None:  # outside the lock: a slow Redis never blocks local subscribers
            await self.bus.append_event(self.message_id, seq, kind, payload)

    async def pump(self) -> None:
        try:
            while (item := await self.out.get(ping_every=3600)) is not None:
                if item is PING:
                    continue
                await self._append(*item)
            await self._finished_evt.wait()  # the terminal state is known only after persistence
            if (term := self.terminal()) is not None:
                await self._append(*term)
        finally:
            async with self._cond:
                self.closed = True
                self._cond.notify_all()
            if self.bus is not None and self.status != "streaming":
                await self.bus.expire_events(self.message_id)  # keep the tail briefly for late reattach

    # ---- readers ----------------------------------------------------------------
    async def subscribe(self, after: int = 0, ping_every: float = 15.0) -> AsyncIterator[Any]:
        """Yield logged (seq, kind, payload) tuples with seq > after, then the live tail.

        Yields PING when idle for `ping_every` seconds. Ends once the pump has closed and the log is drained.
        """
        while True:
            ping = False
            async with self._cond:
                pending = [e for e in self.log if e[0] > after]
                if not pending:
                    if self.closed:
                        return
                    try:
                        await asyncio.wait_for(self._cond.wait(), ping_every)
                    except TimeoutError:
                        ping = True
                    if not ping:
                        continue  # woken: re-read the log
            if pending:
                for entry in pending:
                    after = entry[0]
                    yield entry
            elif ping:
                yield PING

    # ---- attach / grace ---------------------------------------------------------
    def attach(self) -> None:
        self.attached += 1
        if self._grace:
            self._grace.cancel()
            self._grace = None

    def detach(self) -> None:
        self.attached = max(0, self.attached - 1)

    def on_client_gone(self, grace: float) -> None:
        """A bare disconnect starts a grace timer. A reattach within it cancels the timer."""
        if self.attached <= 1 and not self.finished and self._grace is None:
            self._grace = asyncio.get_running_loop().call_later(grace, lambda: self.cancel("disconnect"))

    def cancel(self, reason: str) -> None:
        self.cancel_event.set()
        if self.task and not self.task.done():
            self.task.cancel()  # hard: interrupts the in-flight LLM or tool await


class RunRegistry:
    """In-process registry of live runs, keyed by assistant message id."""

    def __init__(self, linger_s: float = LINGER_S, bus: Any = None) -> None:
        self._runs: dict[str, Run] = {}
        self._linger_s = linger_s
        self._bus = bus

    def get(self, message_id: str) -> Run | None:
        return self._runs.get(str(message_id))

    def active(self) -> list[Run]:
        return [r for r in self._runs.values() if not r.finished]

    def start(
        self,
        message_id: str,
        user_id: str,
        coro_factory: Callable[[Run], Awaitable[Any]],
        thread_id: str = "",
    ) -> Run:
        run = Run(message_id, user_id, bus=self._bus)
        run.thread_id = str(thread_id)
        self._runs[run.message_id] = run
        run.pump_task = asyncio.create_task(run.pump())
        run.task = asyncio.create_task(coro_factory(run))
        run.task.add_done_callback(lambda _t: self._on_done(run))
        return run

    def _on_done(self, run: Run) -> None:
        if not run.finished:  # the run task died without reporting (e.g. cancelled before its finally ran)
            run.finish("aborted", "aborted")
        asyncio.get_running_loop().call_later(self._linger_s, self._evict, run)

    def _evict(self, run: Run) -> None:
        # A resumed message reuses its id, so only drop the entry if it is still this run.
        if self._runs.get(run.message_id) is run:
            del self._runs[run.message_id]

    async def shutdown(self, grace_s: float = 20.0) -> None:
        """Cancel active runs and wait for them to persist as aborted."""
        runs = self.active()
        for run in runs:
            run.cancel("shutdown")
        tasks = [r.task for r in runs if r.task]
        if tasks:
            await asyncio.wait(tasks, timeout=grace_s)
