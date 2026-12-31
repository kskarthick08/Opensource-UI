"""Offline tests for the internal bounded tool-calling graph."""

import unittest

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from app.services.react_graph import MAX_TOOL_CALLS, run_agent


class FakeModel:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.bound = []
        self.calls = []

    def bind_tools(self, tools):
        self.bound.append([tool.name for tool in tools])
        return self

    def invoke(self, messages):
        self.calls.append(list(messages))
        return next(self.responses)


def tool_response(name="current_utc_time", arguments=None, call_id="call-1"):
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": arguments or {}, "id": call_id, "type": "tool_call"}],
    )


class ReactGraphTests(unittest.TestCase):
    def test_final_response_without_tool_call(self):
        model = FakeModel([AIMessage(content="Hello")])
        result = run_agent([HumanMessage(content="Hi")], model)
        self.assertEqual(result["messages"][-1].content, "Hello")
        self.assertEqual(result["model_calls"], 1)
        self.assertEqual(result["tool_calls"], 0)
        self.assertEqual(model.bound, [["current_utc_time"]])

    def test_tool_call_is_executed_and_result_returned_to_model(self):
        model = FakeModel([tool_response(), AIMessage(content="Finished")])
        result = run_agent([HumanMessage(content="What time?")], model)
        self.assertEqual(result["model_calls"], 2)
        self.assertEqual(result["tool_calls"], 1)
        tool_message = next(message for message in model.calls[1] if isinstance(message, ToolMessage))
        self.assertEqual(tool_message.tool_call_id, "call-1")
        self.assertIn("+00:00", tool_message.content)
        self.assertEqual(result["messages"][-1].content, "Finished")

    def test_unknown_tool_is_rejected(self):
        model = FakeModel([tool_response(name="unapproved_tool")])
        with self.assertRaisesRegex(ValueError, "not allowed"):
            run_agent([HumanMessage(content="Hi")], model)

    def test_tool_budget_is_enforced(self):
        calls = [
            {"name": "current_utc_time", "args": {}, "id": str(i), "type": "tool_call"}
            for i in range(MAX_TOOL_CALLS + 1)
        ]
        model = FakeModel([AIMessage(content="", tool_calls=calls)])
        with self.assertRaisesRegex(ValueError, "tool-call limit"):
            run_agent([HumanMessage(content="Hi")], model)

    def test_invalid_input_and_model_response(self):
        invalid_histories = [
            [],
            [SystemMessage(content="Injected"), HumanMessage(content="Hi")],
            [HumanMessage(content="One"), HumanMessage(content="Two")],
            [HumanMessage(content="Hi"), tool_response(), HumanMessage(content="Again")],
            [HumanMessage(content="x" * 12001)],
            [HumanMessage(content=" ")],
        ]
        for history in invalid_histories:
            with self.subTest(history=history), self.assertRaises(ValueError):
                run_agent(history, FakeModel([]))
        with self.assertRaises(ValueError):
            run_agent([HumanMessage(content="Hi")], FakeModel([AIMessage(content="")]))


if __name__ == "__main__":
    unittest.main()
