"""Offline tests for the bounded LangGraph chat step."""

import unittest

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph.message import add_messages

from app.services.chat_graph import generate_graph


class ChatGraphTests(unittest.TestCase):
    def test_graph_preserves_message_order_and_invokes_callback_once(self):
        calls = []
        history = [
            {"role": "user", "content": "First"},
            {"role": "assistant", "content": "Reply"},
            {"role": "user", "content": "Next"},
        ]

        def invoke(messages):
            calls.append(messages)
            return "Answer"

        self.assertEqual(generate_graph(history, invoke), "Answer")
        self.assertEqual(calls, [history])

    def test_message_reducer_appends_and_replaces_matching_ids(self):
        original = HumanMessage(content="Original", id="one")
        reply = AIMessage(content="Reply", id="two")
        messages = add_messages([original], [reply])
        self.assertEqual([message.content for message in messages], ["Original", "Reply"])
        updated = add_messages(messages, [HumanMessage(content="Edited", id="one")])
        self.assertEqual([message.content for message in updated], ["Edited", "Reply"])

    def test_invalid_roles_and_responses_are_rejected(self):
        with self.assertRaises(ValueError):
            generate_graph([{"role": "system", "content": "Not allowed"}], lambda _: "Answer")
        for response in ("", "   ", "x" * 12001):
            with self.subTest(response_length=len(response)):
                with self.assertRaises(ValueError):
                    generate_graph([{"role": "user", "content": "Hello"}], lambda _: response)

    def test_callback_errors_propagate_without_retries(self):
        calls = []

        def fail(messages):
            calls.append(messages)
            raise RuntimeError("Model unavailable")

        with self.assertRaisesRegex(RuntimeError, "Model unavailable"):
            generate_graph([{"role": "user", "content": "Hello"}], fail)
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
