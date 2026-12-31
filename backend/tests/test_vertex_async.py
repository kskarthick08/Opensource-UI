"""Offline async Vertex streaming tests."""

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.services.llm import ProviderError, stream_vertex_async


class FakeAsyncClient:
    def __init__(self, source):
        self.source = source
        self.models = self
        self.closed = False
        self.call = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        self.closed = True

    async def generate_content_stream(self, **kwargs):
        self.call = kwargs
        return self.source


class VertexAsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_streams_chunks_and_closes(self):
        async def source():
            yield SimpleNamespace(text="Hello")
            yield SimpleNamespace(text=None)
            yield SimpleNamespace(text=" world")

        client = MagicMock()
        aio = FakeAsyncClient(source())
        client.aio = aio
        credentials = object()
        with patch("google.auth.default", return_value=(credentials, None)), \
             patch("google.genai.Client", return_value=client) as factory:
            chunks = [chunk async for chunk in stream_vertex_async([{"role": "user", "content": "Hi"}])]
        self.assertEqual(chunks, ["Hello", " world"])
        self.assertTrue(aio.closed)
        self.assertEqual(aio.call["model"], "gemini-3.5-flash")
        self.assertIs(factory.call_args.kwargs["credentials"], credentials)
        client.close.assert_called_once()

    async def test_cancellation_interrupts_blocked_iterator(self):
        blocked = asyncio.Event()
        closed = asyncio.Event()

        async def source():
            try:
                yield SimpleNamespace(text="first")
                await blocked.wait()
                yield SimpleNamespace(text="second")
            finally:
                closed.set()

        client = MagicMock()
        aio = FakeAsyncClient(source())
        client.aio = aio
        with patch("google.auth.default", return_value=(object(), None)), \
             patch("google.genai.Client", return_value=client):
            stream = stream_vertex_async([{"role": "user", "content": "Hi"}])
            self.assertEqual(await anext(stream), "first")
            task = asyncio.create_task(anext(stream))
            await asyncio.sleep(0)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            await asyncio.wait_for(closed.wait(), timeout=1)
        self.assertTrue(aio.closed)
        client.close.assert_called_once()

    async def test_invalid_or_empty_output_is_rejected(self):
        for text in (" ", "x" * 12001):
            async def source():
                yield SimpleNamespace(text=text)

            client = MagicMock()
            aio = FakeAsyncClient(source())
            client.aio = aio
            with self.subTest(length=len(text)), \
                 patch("google.auth.default", return_value=(object(), None)), \
                 patch("google.genai.Client", return_value=client):
                with self.assertRaises(ProviderError):
                    _ = [chunk async for chunk in stream_vertex_async([{"role": "user", "content": "Hi"}])]
                self.assertTrue(aio.closed)
                client.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
