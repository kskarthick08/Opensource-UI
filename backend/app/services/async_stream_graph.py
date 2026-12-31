"""Internal async LangGraph streaming; not a durable or externally exposed executor."""

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.runtime import Runtime


class AsyncStreamState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]


@dataclass(frozen=True)
class AsyncStreamContext:
    stream_model: Callable[[list[dict[str, str]]], AsyncIterator[str]]


async def invoke_model(state: AsyncStreamState, runtime: Runtime[AsyncStreamContext]) -> dict:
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

    source = runtime.context.stream_model(history)
    writer = get_stream_writer()
    parts = []
    size = 0
    try:
        async for chunk in source:
            if not isinstance(chunk, str):
                raise ValueError("Invalid model chunk")
            size += len(chunk)
            if size > 12000:
                raise ValueError("Model response too large")
            if chunk:
                parts.append(chunk)
                writer(chunk)
    finally:
        close = getattr(source, "aclose", None)
        if callable(close):
            await close()
    text = "".join(parts)
    if not text.strip():
        raise ValueError("Empty model response")
    return {"messages": [AIMessage(content=text)]}


_builder = StateGraph(AsyncStreamState, context_schema=AsyncStreamContext)
_builder.add_node("model", invoke_model)
_builder.add_edge(START, "model")
_builder.add_edge("model", END)
_graph = _builder.compile()


async def stream_graph_async(
    messages: list[dict[str, str]],
    stream: Callable[[list[dict[str, str]]], AsyncIterator[str]],
) -> AsyncIterator[str]:
    """Yield model chunks; closing this iterator cancels graph consumption."""
    converted = []
    for message in messages:
        role, content = message["role"], message["content"]
        if role == "user":
            converted.append(HumanMessage(content=content))
        elif role == "assistant":
            converted.append(AIMessage(content=content))
        else:
            raise ValueError("Unsupported message role")
    events = _graph.astream(
        {"messages": converted},
        context=AsyncStreamContext(stream_model=stream),
        config={"recursion_limit": 4},
        stream_mode="custom",
    )
    try:
        async for event in events:
            yield event
    finally:
        await events.aclose()
