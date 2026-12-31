"""Redis-backed coordination (doc 01 data tier, doc 03 3.10/3.11, doc 05 5.1/5.13).

One small interface with two implementations:
  * RedisBus   - production: rate-limit counters, SSE replay buffer, cancel pub/sub, per-user events, idempotency.
  * MemoryBus  - tests and single-process dev; same semantics, no network.

Redis is never a hard dependency of a chat turn. Every RedisBus call degrades (rate limit fails open, publishes are
dropped, reads return nothing) and a circuit breaker skips Redis for a cooldown after a failure, so an outage costs one
slow attempt instead of one per event.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import defaultdict, deque
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any, TypeVar

log = logging.getLogger("moa.bus")

T = TypeVar("T")

REPLAY_CAP = 500
REPLAY_TTL_S = 600
CANCEL_CHANNEL = "run:cancel"
COOLDOWN_S = 10.0


def user_channel(user_id: Any) -> str:
    return f"user:{user_id}:events"


class MemoryBus:
    def __init__(self) -> None:
        self._counters: dict[str, tuple[int, float]] = {}
        self._events: dict[str, deque[tuple[int, str, dict[str, Any]]]] = defaultdict(lambda: deque(maxlen=REPLAY_CAP))
        self._subs: dict[str, list[asyncio.Queue[str]]] = defaultdict(list)
        self._idem: dict[str, tuple[str, float]] = {}

    async def incr_window(self, key: str, window_s: int) -> int:
        now = time.monotonic()
        count, expires = self._counters.get(key, (0, 0.0))
        if expires <= now:
            count, expires = 0, now + window_s
        self._counters[key] = (count + 1, expires)
        return count + 1

    async def append_event(self, message_id: str, seq: int, kind: str, payload: dict[str, Any]) -> None:
        self._events[message_id].append((seq, kind, payload))

    async def read_events(self, message_id: str, after: int = 0) -> list[tuple[int, str, dict[str, Any]]]:
        return [e for e in self._events.get(message_id, ()) if e[0] > after]

    async def expire_events(self, message_id: str, ttl_s: int = REPLAY_TTL_S) -> None:
        return None  # in-memory buffers are dropped with the process

    async def publish(self, channel: str, message: str) -> None:
        for q in list(self._subs.get(channel, ())):
            q.put_nowait(message)

    async def subscribe(self, channel: str) -> AsyncIterator[str]:
        q: asyncio.Queue[str] = asyncio.Queue()
        self._subs[channel].append(q)
        try:
            while True:
                yield await q.get()
        finally:
            self._subs[channel].remove(q)

    async def idem_get(self, key: str) -> str | None:
        item = self._idem.get(key)
        if item and item[1] > time.monotonic():
            return item[0]
        self._idem.pop(key, None)
        return None

    async def idem_set(self, key: str, value: str, ttl_s: int = 86_400) -> bool:
        """Set only if absent. True when this call stored the value."""
        if await self.idem_get(key) is not None:
            return False
        self._idem[key] = (value, time.monotonic() + ttl_s)
        return True

    async def idem_put(self, key: str, value: str, ttl_s: int = 86_400) -> None:
        """Overwrite the stored value (replaces the 'pending' marker with the created message id)."""
        self._idem[key] = (value, time.monotonic() + ttl_s)

    async def idem_del(self, key: str) -> None:
        self._idem.pop(key, None)

    async def close(self) -> None:
        return None


class RedisBus:
    def __init__(self, url: str, cooldown_s: float = COOLDOWN_S) -> None:
        self._url = url
        self._r: Any = None
        self._cooldown_s = cooldown_s
        self._down_until = 0.0

    def _client(self) -> Any:
        if self._r is None:
            import redis.asyncio as aioredis

            self._r = aioredis.from_url(self._url, decode_responses=True, socket_connect_timeout=1,
                                        socket_timeout=3)
        return self._r

    @property
    def available(self) -> bool:
        return time.monotonic() >= self._down_until

    async def _call(self, what: str, default: T, fn: Callable[[Any], Awaitable[T]]) -> T:
        """Run one Redis operation. While the breaker is open nothing touches the network."""
        if not self.available:
            return default
        try:
            return await fn(self._client())
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            self._down_until = time.monotonic() + self._cooldown_s
            log.warning("redis %s failed (%s); skipping Redis for %.0fs", what, exc, self._cooldown_s)
            return default

    async def incr_window(self, key: str, window_s: int) -> int:
        """Fixed-window counter. Fails open (returns 0) if Redis is down: limits must not take chat down."""

        async def op(r: Any) -> int:
            pipe = r.pipeline()
            pipe.incr(key)
            pipe.expire(key, window_s, nx=True)
            count, _ = await pipe.execute()
            return int(count)

        return await self._call("rate limit", 0, op)

    async def append_event(self, message_id: str, seq: int, kind: str, payload: dict[str, Any]) -> None:
        key = f"run:{message_id}:events"

        async def op(r: Any) -> None:
            pipe = r.pipeline()
            pipe.rpush(key, json.dumps([seq, kind, payload], separators=(",", ":"), default=str))
            pipe.ltrim(key, -REPLAY_CAP, -1)
            pipe.expire(key, REPLAY_TTL_S)
            await pipe.execute()

        await self._call("replay append", None, op)

    async def read_events(self, message_id: str, after: int = 0) -> list[tuple[int, str, dict[str, Any]]]:
        async def op(r: Any) -> list[str]:
            return await r.lrange(f"run:{message_id}:events", 0, -1)

        out = []
        for item in await self._call("replay read", [], op):
            seq, kind, payload = json.loads(item)
            if seq > after:
                out.append((seq, kind, payload))
        return out

    async def expire_events(self, message_id: str, ttl_s: int = REPLAY_TTL_S) -> None:
        async def op(r: Any) -> None:
            await r.expire(f"run:{message_id}:events", ttl_s)

        await self._call("replay expire", None, op)

    async def publish(self, channel: str, message: str) -> None:
        async def op(r: Any) -> None:
            await r.publish(channel, message)

        await self._call("publish", None, op)

    async def subscribe(self, channel: str) -> AsyncIterator[str]:
        """Yield messages forever, reconnecting with backoff. Cancel the consuming task to stop."""
        import redis.asyncio as aioredis

        delay = 1.0
        while True:
            pubsub = None
            sub_client = None
            try:
                # A dedicated connection: an idle channel must not hit the 3s read timeout of the shared client.
                # The health check pings periodically so a dead connection is still noticed.
                sub_client = aioredis.from_url(self._url, decode_responses=True, socket_connect_timeout=1,
                                               socket_timeout=None, health_check_interval=15)
                pubsub = sub_client.pubsub()
                await pubsub.subscribe(channel)
                delay = 1.0
                async for msg in pubsub.listen():
                    if msg.get("type") == "message":
                        yield msg["data"]
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                log.warning("subscribe %s lost (%s), retrying in %.0fs", channel, exc, delay)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 15.0)
            finally:
                for closable in (pubsub, sub_client):
                    if closable is not None:
                        try:
                            await closable.aclose()
                        except Exception:  # noqa: BLE001
                            pass

    async def idem_get(self, key: str) -> str | None:
        async def op(r: Any) -> str | None:
            return await r.get(f"idem:{key}")

        return await self._call("idempotency read", None, op)

    async def idem_set(self, key: str, value: str, ttl_s: int = 86_400) -> bool:
        async def op(r: Any) -> bool:
            return bool(await r.set(f"idem:{key}", value, nx=True, ex=ttl_s))

        return await self._call("idempotency write", True, op)  # fail open: a rare duplicate beats a refused message

    async def idem_put(self, key: str, value: str, ttl_s: int = 86_400) -> None:
        async def op(r: Any) -> None:
            await r.set(f"idem:{key}", value, ex=ttl_s)

        await self._call("idempotency put", None, op)

    async def idem_del(self, key: str) -> None:
        async def op(r: Any) -> None:
            await r.delete(f"idem:{key}")

        await self._call("idempotency delete", None, op)

    async def close(self) -> None:
        if self._r is not None:
            await self._r.aclose()
            self._r = None
