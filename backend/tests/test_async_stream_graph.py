"""Offline tests for the internal asynchronous streaming graph."""

import asyncio
import unittest

from app.services.async_stream_graph import stream_graph_async


class AsyncStreamGraphTests(unittest.IsolatedAsyncioTestCase):
    async def test_incremental_output_and_history(self):
        release = asyncio.Event()
        observed = []

        async def provider(messages):
            observed.append(messages)
            yield "Hello"
            await release.wait()
            yield " world"

        history = [{"role": "user", "content": "Hi"}]
        stream = stream_graph_async(history, provider)
        try:
            self.assertEqual(await asyncio.wait_for(anext(stream), 2), "Hello")
            release.set()
            self.assertEqual([item async for item in stream], [" world"])
            self.assertEqual(observed, [history])
        finally:
            release.set()
            await stream.aclose()

    async def test_close_cancels_blocked_provider(self):
        entered = asyncio.Event()
        closed = asyncio.Event()
        never = asyncio.Event()

        async def provider(_messages):
            try:
                yield "first"
                entered.set()
                await never.wait()
            finally:
                closed.set()

        stream = stream_graph_async([{"role": "user", "content": "Hi"}], provider)
        self.assertEqual(await asyncio.wait_for(anext(stream), 2), "first")
        await asyncio.wait_for(entered.wait(), 2)
        try:
            await asyncio.wait_for(stream.aclose(), 2)
            await asyncio.wait_for(closed.wait(), 2)
        finally:
            never.set()

    async def test_invalid_and_oversized_output(self):
        async def empty(_messages):
            yield " "

        async def oversized(_messages):
            yield "x" * 12001

        for provider in (empty, oversized):
            with self.subTest(provider=provider.__name__):
                with self.assertRaises(ValueError):
                    _ = [item async for item in stream_graph_async(
                        [{"role": "user", "content": "Hi"}], provider
                    )]


if __name__ == "__main__":
    unittest.main()
