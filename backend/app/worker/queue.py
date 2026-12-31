"""Job enqueuing for the API process. Enqueue failures are logged and swallowed: chat must never depend on Redis."""
from __future__ import annotations

import logging
import os
from typing import Any

log = logging.getLogger("moa.queue")


class NullQueue:
    """Used when no worker is configured (tests, local runs without Redis)."""

    async def enqueue(self, name: str, *args: Any) -> bool:
        return False

    async def close(self) -> None:
        return None


class ArqQueue:
    """Lazily connects to Redis on first use, so API start-up does not require Redis to be up."""

    def __init__(self, redis_url: str | None = None) -> None:
        self._url = redis_url or os.environ.get("REDIS_URL", "redis://redis:6379/0")
        self._pool: Any = None

    async def enqueue(self, name: str, *args: Any) -> bool:
        try:
            if self._pool is None:
                from arq import create_pool
                from arq.connections import RedisSettings

                settings = RedisSettings.from_dsn(self._url)
                settings.conn_retries = 0  # fail fast: a Redis outage must not stall the chat turn
                settings.conn_timeout = 2
                self._pool = await create_pool(settings)
            await self._pool.enqueue_job(name, *args)
            return True
        except Exception:  # noqa: BLE001 - background work is best effort
            log.warning("could not enqueue %s", name, exc_info=True)
            self._pool = None  # reconnect on the next call
            return False

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None
