"""Bounded, request-scoped chat graph without tools or checkpoint persistence."""

from dataclasses import dataclass
from typing import Annotated, Callable, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.runtime import Runtime


class ChatState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]


@dataclass(frozen=True)
class ChatContext:
    invoke_model: Callable[[list[dict[str, str]]], str]


def invoke_model(state: ChatState, runtime: Runtime[ChatContext]) -> dict:
    messages = []
    for message in state["messages"]:
        if isinstance(message, HumanMessage):
            role = "user"
        elif isinstance(message, AIMessage):
            role = "assistant"
        else:
            raise ValueError("Unsupported graph message type")
        if not isinstance(message.content, str):
            raise ValueError("Only text messages are supported")
        messages.append({"role": role, "content": message.content})
    text = runtime.context.invoke_model(messages)
    if not isinstance(text, str) or not text.strip() or len(text) > 12000:
        raise ValueError("Invalid provider response")
    return {"messages": [AIMessage(content=text)]}


_builder = StateGraph(ChatState, context_schema=ChatContext)
_builder.add_node("model", invoke_model)
_builder.add_edge(START, "model")
_builder.add_edge("model", END)
_graph = _builder.compile()


def generate_graph(messages: list[dict[str, str]], invoke: Callable[[list[dict[str, str]]], str]) -> str:
    """Invoke one bounded model step using request-scoped provider authorization."""
    converted = []
    for message in messages:
        role, content = message["role"], message["content"]
        if role == "user":
            converted.append(HumanMessage(content=content))
        elif role == "assistant":
            converted.append(AIMessage(content=content))
        else:
            raise ValueError("Unsupported message role")
    result = _graph.invoke(
        {"messages": converted},
        context=ChatContext(invoke_model=invoke),
        config={"recursion_limit": 4},
    )
    final = result["messages"][-1]
    if not isinstance(final, AIMessage) or not isinstance(final.content, str):
        raise ValueError("Invalid graph output")
    return final.content
