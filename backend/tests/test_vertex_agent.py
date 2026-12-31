"""Offline Vertex tool-call adapter tests; no credentials or network."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from google.genai import types
from langchain_core.messages import HumanMessage

from app.services.react_graph import current_utc_time, run_agent
from app.services.vertex_agent import VertexAgentModel


def response(content):
    return SimpleNamespace(candidates=[SimpleNamespace(content=content)])


class VertexAgentTests(unittest.TestCase):
    def test_tool_call_round_trip_preserves_provider_content(self):
        client = MagicMock()
        call = types.Content(
            role="model",
            parts=[types.Part(
                function_call=types.FunctionCall(name="current_utc_time", args={}),
                thought_signature=b"signature",
            )],
        )
        final = types.Content(role="model", parts=[types.Part(text="The time is available.")])
        client.models.generate_content.side_effect = [response(call), response(final)]
        credentials = object()
        with patch("app.services.vertex_agent.genai.Client", return_value=client) as factory:
            model = VertexAgentModel(credentials)
            try:
                result = run_agent([HumanMessage(content="What time is it?")], model)
            finally:
                model.close()
        self.assertEqual(result["messages"][-1].content, "The time is available.")
        self.assertEqual(result["tool_calls"], 1)
        self.assertEqual(factory.call_args.kwargs["project"], "nttdataips")
        self.assertEqual(factory.call_args.kwargs["location"], "global")
        self.assertIs(factory.call_args.kwargs["credentials"], credentials)
        calls = client.models.generate_content.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertTrue(calls[0].kwargs["config"].automatic_function_calling.disable)
        sent = calls[1].kwargs["contents"]
        self.assertEqual(sent[1].parts[0].thought_signature, b"signature")
        self.assertEqual(sent[2].parts[0].function_response.name, "current_utc_time")
        client.close.assert_called_once()

    def test_unapproved_tool_configuration_is_rejected(self):
        client = MagicMock()
        with patch("app.services.vertex_agent.genai.Client", return_value=client):
            model = VertexAgentModel(object())
            with self.assertRaises(ValueError):
                model.bind_tools([SimpleNamespace(name="unapproved")])
            model.close()
        client.models.generate_content.assert_not_called()

    def test_unknown_provider_function_is_rejected(self):
        client = MagicMock()
        client.models.generate_content.return_value = response(types.Content(
            role="model",
            parts=[types.Part(function_call=types.FunctionCall(name="unapproved", args={}))],
        ))
        with patch("app.services.vertex_agent.genai.Client", return_value=client):
            model = VertexAgentModel(object()).bind_tools([current_utc_time])
            with self.assertRaises(ValueError):
                model.invoke([HumanMessage(content="Hello")])
            model.close()


if __name__ == "__main__":
    unittest.main()
