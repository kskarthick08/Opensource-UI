"""Offline tests for the internal streaming graph."""

import threading
import unittest

from app.services.stream_graph import stream_graph


class StreamGraphTests(unittest.TestCase):
    def test_chunks_are_delivered_before_provider_finishes(self):
        release = threading.Event()
        observed = []

        def provider(messages):
            observed.append(messages)
            yield "Hello"
            if not release.wait(timeout=2):
                raise TimeoutError("Test did not release provider")
            yield " world"

        history = [{"role": "user", "content": "Hi"}]
        stream = stream_graph(history, provider)
        try:
            self.assertEqual(next(stream), "Hello")
            release.set()
            self.assertEqual(list(stream), [" world"])
            self.assertEqual(observed, [history])
        finally:
            release.set()
            stream.close()

    def test_closing_stream_closes_provider(self):
        release = threading.Event()
        closed = threading.Event()

        def provider(_messages):
            try:
                yield "first"
                release.wait(timeout=2)
                yield "second"
            finally:
                closed.set()

        stream = stream_graph([{"role": "user", "content": "Hi"}], provider)
        try:
            self.assertEqual(next(stream), "first")
        finally:
            release.set()
            stream.close()
        self.assertTrue(closed.wait(timeout=3), "Provider iterator was not closed")

    def test_invalid_output_and_roles_are_rejected(self):
        with self.assertRaises(ValueError):
            list(stream_graph([{"role": "system", "content": "Not allowed"}], lambda _: iter(["ok"])))
        with self.assertRaises(ValueError):
            list(stream_graph([{"role": "user", "content": "Hi"}], lambda _: iter([" "])))

    def test_oversized_stream_is_rejected(self):
        with self.assertRaises(ValueError):
            list(stream_graph([{"role": "user", "content": "Hi"}], lambda _: iter(["x" * 12001])))


if __name__ == "__main__":
    unittest.main()
