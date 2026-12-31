"""Offline tests for the internal streaming executor."""

import asyncio
import threading
import unittest
from unittest.mock import patch
from uuid import uuid4

from app.services import stream_executor


class StreamExecutorTests(unittest.IsolatedAsyncioTestCase):
    async def test_persists_chunks_then_completes(self):
        thread_id, run_id, user_id = uuid4(), uuid4(), uuid4()

        async def provider(_messages):
            yield "Hello"
            yield " world"

        with patch.object(stream_executor.stream_store, "append_chunk", return_value=True) as append, \
             patch.object(stream_executor.stream_store, "complete_stream", return_value=True) as complete, \
             patch.object(stream_executor.stream_store, "fail_stream") as fail:
            await stream_executor.execute_stream(
                thread_id, run_id, user_id, [{"role": "user", "content": "Hi"}], provider
            )
        self.assertEqual([call.args[-1] for call in append.call_args_list], ["Hello", " world"])
        complete.assert_called_once_with(thread_id, run_id, user_id)
        fail.assert_not_called()

    async def test_provider_failure_records_failure(self):
        async def provider(_messages):
            yield "partial"
            raise RuntimeError("private provider error")

        with patch.object(stream_executor.stream_store, "append_chunk", return_value=True), \
             patch.object(stream_executor.stream_store, "complete_stream") as complete, \
             patch.object(stream_executor.stream_store, "fail_stream", return_value=True) as fail:
            await stream_executor.execute_stream(
                uuid4(), uuid4(), uuid4(), [{"role": "user", "content": "Hi"}], provider
            )
        complete.assert_not_called()
        fail.assert_called_once()

    async def test_cancelled_run_closes_blocked_provider(self):
        blocked = asyncio.Event()
        closed = asyncio.Event()
        first_saved = asyncio.Event()
        cancelled = threading.Event()

        async def provider(_messages):
            try:
                yield "first"
                await blocked.wait()
                yield "late"
            finally:
                closed.set()

        # Signal the event loop from the mocked storage worker.
        loop = asyncio.get_running_loop()

        def save(*_args):
            cancelled.set()
            loop.call_soon_threadsafe(first_saved.set)
            return True

        with patch.object(stream_executor.stream_store, "append_chunk", side_effect=save) as saved, \
             patch.object(stream_executor.stream_store, "complete_stream") as complete, \
             patch.object(stream_executor.stream_store, "fail_stream") as fail, \
             patch.object(stream_executor, "run_is_active", side_effect=lambda *_args: not cancelled.is_set()), \
             patch.object(stream_executor, "POLL_SECONDS", 0.01):
            try:
                await asyncio.wait_for(
                    stream_executor.execute_stream(
                        uuid4(), uuid4(), uuid4(), [{"role": "user", "content": "Hi"}], provider
                    ),
                    timeout=2,
                )
                await asyncio.wait_for(first_saved.wait(), timeout=1)
                await asyncio.wait_for(closed.wait(), timeout=1)
            finally:
                blocked.set()
        self.assertEqual(saved.call_count, 1)
        complete.assert_not_called()
        fail.assert_not_called()


if __name__ == "__main__":
    unittest.main()
