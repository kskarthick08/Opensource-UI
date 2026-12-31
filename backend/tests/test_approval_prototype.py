"""Offline tests for the disconnected approval interrupt experiment."""

import unittest
from uuid import uuid4

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.services.approval_prototype import build_approval_prototype


class ApprovalPrototypeTests(unittest.TestCase):
    def setUp(self):
        self.graph = build_approval_prototype(InMemorySaver())
        self.config = {"configurable": {"thread_id": str(uuid4())}}

    def test_pauses_and_resumes_for_each_decision(self):
        for decision in ("allow", "deny"):
            with self.subTest(decision=decision):
                graph = build_approval_prototype(InMemorySaver())
                config = {"configurable": {"thread_id": str(uuid4())}}
                result = graph.invoke({"prompt": "Allow this action?"}, config)
                self.assertEqual(result["__interrupt__"][0].value, {
                    "kind": "approval",
                    "prompt": "Allow this action?",
                    "options": ["allow", "deny"],
                })
                self.assertNotIn("decision", graph.get_state(config).values)
                resumed = graph.invoke(Command(resume=decision), config)
                self.assertEqual(resumed["decision"], decision)
                self.assertFalse(graph.get_state(config).next)

    def test_invalid_resume_fails_closed(self):
        self.graph.invoke({"prompt": "Allow this action?"}, self.config)
        with self.assertRaisesRegex(ValueError, "Invalid approval decision"):
            self.graph.invoke(Command(resume="yes"), self.config)
        self.assertNotIn("decision", self.graph.get_state(self.config).values)

    def test_invalid_prompt_is_rejected_before_interrupt(self):
        for prompt in ("", " ", "x" * 501, None):
            with self.subTest(prompt=prompt):
                config = {"configurable": {"thread_id": str(uuid4())}}
                with self.assertRaisesRegex(ValueError, "Invalid approval prompt"):
                    self.graph.invoke({"prompt": prompt}, config)


if __name__ == "__main__":
    unittest.main()
