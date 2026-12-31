"""Internal LangGraph streaming primitives; not an API or durable run executor."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.runtime import Runtime


class StreamState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]


@dataclass(frozen=True)
class StreamContext:
    stream_model: Callable[[list[dict[str, str]]], Iterator[str]]


def stream_model(state: StreamState, runtime: Runtime[StreamContext]) -> dict:
    history = []
    for message in state["messages"]:
        if isinstance(message, HumanMessage):
            role = "user"
        elif isinstance(message, AIMessage):
            role = "assistant"
        else:
            raise ValueError("Unsupported graph message type")
        if not isinstance(message.content, str):
            raise ValueError("Only text messages are supported")
        history.append({"role": role, "content": message.content})

    writer = get_stream_writer()
    parts: list[str] = []
    size = 0
    source = runtime.context.stream_model(history)
    try:
        for chunk in source:
            if not isinstance(chunk, str):
                raise ValueError("Invalid model chunk")
            size += len(chunk)
            if size > 12000:
                raise ValueError("Model response too large")
            if chunk:
                parts.append(chunk)
                writer(chunk)
    finally:
        close = getattr(source, "close", None)
        if callable(close):
            close()
    text = "".join(parts)
    if not text.strip():
        raise ValueError("Empty model response")
    return {"messages": [AIMessage(content=text)]}


_builder = StateGraph(StreamState, context_schema=StreamContext)
_builder.add_node("model", stream_model)
_builder.add_edge(START, "model")
_builder.add_edge("model", END)
_graph = _builder.compile()


def stream_graph(
    messages: list[dict[str, str]],
    stream: Callable[[list[dict[str, str]]], Iterator[str]],
) -> Iterator[str]:
    """Yield model chunks; callers must close the iterator on cancellation."""
    converted = []
    for message in messages:
        role, content = message["role"], message["content"]
        if role == "user":
            converted.append(HumanMessage(content=content))
        elif role == "assistant":
            converted.append(AIMessage(content=content))
        else:
            raise ValueError("Unsupported message role")
    events = _graph.stream(
        {"messages": converted},
        context=StreamContext(stream_model=stream),
        config={"recursion_limit": 4},
        stream_mode="custom",
    )
    try:
        yield from events
    finally:
        close = getattr(events, "close", None)
        if callable(close):
            close()
