"""Offline tests for the process-local streaming task supervisor."""

import asyncio
import unittest

from app.services.stream_tasks import StreamTasks


class StreamTasksTests(unittest.IsolatedAsyncioTestCase):
    async def test_capacity_and_shutdown(self):
        supervisor = StreamTasks(limit=1)
        started = asyncio.Event()
        stopped = asyncio.Event()

        async def worker():
            try:
                started.set()
                await asyncio.Event().wait()
            finally:
                stopped.set()

        self.assertTrue(supervisor.start(worker()))
        await asyncio.wait_for(started.wait(), 1)
        rejected = worker()
        self.assertFalse(supervisor.start(rejected))
        self.assertIsNone(rejected.cr_frame)
        await asyncio.wait_for(supervisor.shutdown(), 1)
        self.assertTrue(stopped.is_set())
        rejected = worker()
        self.assertFalse(supervisor.start(rejected))
        self.assertIsNone(rejected.cr_frame)

    async def test_completed_task_releases_capacity(self):
        supervisor = StreamTasks(limit=1)
        done = asyncio.Event()

        async def work():
            done.set()

        self.assertTrue(supervisor.start(work()))
        await asyncio.wait_for(done.wait(), 1)
        await asyncio.sleep(0)
        self.assertTrue(supervisor.start(work()))
        await supervisor.shutdown()


if __name__ == "__main__":
    unittest.main()
