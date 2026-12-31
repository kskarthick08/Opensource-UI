"""Bounded internal ReAct graph. Not yet connected to authenticated chat routes."""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Annotated, Any, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.runtime import Runtime


@tool
def current_utc_time() -> str:
    """Return the current UTC date and time in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


class AgentState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    model_calls: int
    tool_calls: int


@dataclass(frozen=True)
class AgentContext:
    # The caller supplies a request-scoped LangChain-compatible chat model.
    model: Any


MAX_MODEL_CALLS = 4
MAX_TOOL_CALLS = 3
MAX_RESPONSE_CHARS = 12000
TOOLS = {current_utc_time.name: current_utc_time}


def model_node(state: AgentState, runtime: Runtime[AgentContext]) -> dict:
    if state["model_calls"] >= MAX_MODEL_CALLS:
        raise ValueError("Agent model-call limit reached")
    model = runtime.context.model.bind_tools(list(TOOLS.values()))
    response = model.invoke(state["messages"])
    if not isinstance(response, AIMessage):
        raise ValueError("Invalid chat model response")
    if response.invalid_tool_calls:
        raise ValueError("Invalid model tool calls")
    if not isinstance(response.content, str) or len(response.content) > MAX_RESPONSE_CHARS:
        raise ValueError("Invalid model response content")
    if not response.tool_calls and not response.content.strip():
        raise ValueError("Empty model response")
    return {"messages": [response], "model_calls": state["model_calls"] + 1}


def route_after_model(state: AgentState) -> str:
    response = state["messages"][-1]
    if not isinstance(response, AIMessage):
        raise ValueError("Missing model response")
    if not response.tool_calls:
        return END
    if state["model_calls"] >= MAX_MODEL_CALLS:
        raise ValueError("Agent model-call limit reached")
    if state["tool_calls"] + len(response.tool_calls) > MAX_TOOL_CALLS:
        raise ValueError("Agent tool-call limit reached")
    return "tools"


def tool_node(state: AgentState) -> dict:
    response = state["messages"][-1]
    if not isinstance(response, AIMessage) or not response.tool_calls:
        raise ValueError("Missing tool calls")
    results = []
    for call in response.tool_calls:
        name = call.get("name")
        call_id = call.get("id")
        arguments = call.get("args")
        if not isinstance(call_id, str) or not call_id or not isinstance(arguments, dict):
            raise ValueError("Invalid tool call")
        selected = TOOLS.get(name)
        if selected is None:
            raise ValueError("Tool is not allowed")
        try:
            output = selected.invoke(arguments)
        except Exception:
            output = "Tool input or execution failed."
        results.append(ToolMessage(content=str(output), tool_call_id=call_id, name=name))
    return {"messages": results, "tool_calls": state["tool_calls"] + len(results)}


_builder = StateGraph(AgentState, context_schema=AgentContext)
_builder.add_node("model", model_node)
_builder.add_node("tools", tool_node)
_builder.add_edge(START, "model")
_builder.add_conditional_edges("model", route_after_model, {"tools": "tools", END: END})
_builder.add_edge("tools", "model")
_graph = _builder.compile()


def run_agent(messages: list[AnyMessage], model: Any) -> AgentState:
    """Execute a bounded, stateless agent run with an injected chat model."""
    if not messages or len(messages) > 29:
        raise ValueError("Invalid agent input")
    total = 0
    for index, message in enumerate(messages):
        expected = HumanMessage if index % 2 == 0 else AIMessage
        if type(message) is not expected or not isinstance(message.content, str):
            raise ValueError("Invalid agent input")
        if not message.content.strip() or len(message.content) > MAX_RESPONSE_CHARS:
            raise ValueError("Invalid agent input")
        if isinstance(message, AIMessage) and (message.tool_calls or message.invalid_tool_calls):
            raise ValueError("Invalid agent input")
        total += len(message.content)
    if not isinstance(messages[-1], HumanMessage) or total > 60000:
        raise ValueError("Invalid agent input")
    return _graph.invoke(
        {"messages": messages, "model_calls": 0, "tool_calls": 0},
        context=AgentContext(model=model),
        config={"recursion_limit": 10},
    )
