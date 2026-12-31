"""Process-local supervision for streaming tasks.

Persistent run status lives in PostgreSQL. This registry does not transfer work
between processes or automatically restart interrupted runs.
"""

import asyncio
from collections.abc import Coroutine
from typing import Any


class StreamTasks:
    def __init__(self, limit: int = 16):
        if limit < 1:
            raise ValueError("Task limit must be positive")
        self._limit = limit
        self._tasks: set[asyncio.Task[None]] = set()
        self._closing = False

    def start(self, work: Coroutine[Any, Any, None]) -> bool:
        """Start work on the current event loop, or close it if at capacity."""
        if self._closing or len(self._tasks) >= self._limit:
            work.close()
            return False
        try:
            task = asyncio.create_task(work)
        except BaseException:
            work.close()
            raise
        self._tasks.add(task)
        task.add_done_callback(self._finished)
        return True

    def _finished(self, task: asyncio.Task[None]) -> None:
        self._tasks.discard(task)
        if not task.cancelled():
            # Retrieve exceptions to avoid unhandled task warnings. The run
            # executor is responsible for recording a sanitized failure.
            task.exception()

    async def shutdown(self) -> None:
        """Reject new tasks, then cancel and await all tracked work."""
        self._closing = True
        tasks = tuple(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()
