"""Offline tests for lifecycle-event SSE polling."""

import asyncio
import json
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi import HTTPException
from starlette.requests import Request

from app.api.routes import run_events


class RunEventStreamTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        limiter = patch.object(run_events, "enforce_rate_limit")
        self.limit = limiter.start()
        self.addCleanup(limiter.stop)

    async def test_rate_limit_rejects_before_database_read(self):
        user = {"id": uuid4(), "session_id": uuid4()}
        request = Request({"type": "http", "headers": []})
        self.limit.side_effect = HTTPException(429, "Too many requests")
        with patch.object(run_events, "read_page") as read_page:
            with self.assertRaises(HTTPException) as error:
                await run_events.stream_run_events(uuid4(), uuid4(), request, after=-1, user=user)
        self.assertEqual(error.exception.status_code, 429)
        read_page.assert_not_called()

    async def test_live_events_then_terminal_completion(self):
        user = {"id": uuid4(), "session_id": uuid4()}
        thread_id, run_id = uuid4(), uuid4()
        request = Request({"type": "http", "headers": []})
        pages = [
            ("running", [{"sequence": 0, "event_type": "started", "payload": {}, "created_at": "test"}]),
            ("completed", [{"sequence": 1, "event_type": "completed", "payload": {}, "created_at": "test"}]),
        ]
        with patch.object(run_events, "read_page", side_effect=pages) as read_page, \
             patch.object(run_events, "require_user", return_value=user), \
             patch.object(run_events, "POLL_SECONDS", 0):
            response = await run_events.stream_run_events(thread_id, run_id, request, after=-1, user=user)
            frames = [frame async for frame in response.body_iterator]
        self.assertEqual(len(frames), 2)
        self.assertIn("id: 0\n", frames[0])
        self.assertIn("id: 1\n", frames[1])
        self.assertEqual(json.loads(frames[1].split("data: ", 1)[1])["type"], "completed")
        self.assertEqual(read_page.call_args_list[1].args[-1], 0)

    async def test_revoked_session_does_not_receive_events(self):
        user = {"id": uuid4(), "session_id": uuid4()}
        request = Request({"type": "http", "headers": []})
        page = ("completed", [{"sequence": 0, "event_type": "started", "payload": {}, "created_at": "test"}])
        with patch.object(run_events, "read_page", return_value=page), \
             patch.object(run_events, "require_user", side_effect=HTTPException(401)):
            response = await run_events.stream_run_events(uuid4(), uuid4(), request, after=-1, user=user)
            frames = [frame async for frame in response.body_iterator]
        self.assertEqual(frames, ['event: error\ndata: {"code":"session_expired"}\n\n'])

    async def test_missing_owned_run_is_not_found(self):
        user = {"id": uuid4(), "session_id": uuid4()}
        request = Request({"type": "http", "headers": []})
        with patch.object(run_events, "read_page", return_value=None):
            with self.assertRaises(HTTPException) as error:
                await run_events.stream_run_events(uuid4(), uuid4(), request, after=-1, user=user)
        self.assertEqual(error.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
