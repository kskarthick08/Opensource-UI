"""Tests for the streaming event outbox."""

import asyncio

import pytest
from app.stream.outbox import PING, Outbox


async def test_coalesces_only_adjacent_text_events():
    out = Outbox()
    out.put("token", {"t": "a"})
    out.put("token", {"t": "b"})
    out.put("thinking", {"t": "c"})
    out.put("agent_step", {"id": "step"})
    out.put("token", {"t": "d"})
    out.close()

    assert await out.get() == ("token", {"t": "ab"})
    assert await out.get() == ("thinking", {"t": "c"})
    assert await out.get() == ("agent_step", {"id": "step"})
    assert await out.get() == ("token", {"t": "d"})
    assert await out.get() is None


async def test_timeout_returns_ping():
    assert await Outbox().get(ping_every=0.001) is PING


async def test_close_wakes_waiting_consumer():
    out = Outbox()
    pending = asyncio.create_task(out.get())
    await asyncio.sleep(0)
    out.close()
    assert await asyncio.wait_for(pending, timeout=1) is None


def test_put_after_close_is_rejected():
    out = Outbox()
    out.close()
    with pytest.raises(RuntimeError):
        out.put("token", {"t": "late"})
