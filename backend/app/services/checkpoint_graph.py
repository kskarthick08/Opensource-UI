"""Internal checkpointed graph prototype. No application startup side effects."""

from dataclasses import dataclass
from typing import Annotated, Callable, TypedDict
from uuid import UUID

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.runtime import Runtime


class CheckpointState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]


@dataclass(frozen=True)
class CheckpointContext:
    invoke_model: Callable[[list[AnyMessage]], str]


def model_node(state: CheckpointState, runtime: Runtime[CheckpointContext]) -> dict:
    text = runtime.context.invoke_model(state["messages"])
    if not isinstance(text, str) or not text.strip() or len(text) > 12000:
        raise ValueError("Invalid model response")
    return {"messages": [AIMessage(content=text)]}


def build_checkpoint_graph(checkpointer):
    """Compile with an explicitly configured saver supplied by the caller."""
    builder = StateGraph(CheckpointState, context_schema=CheckpointContext)
    builder.add_node("model", model_node)
    builder.add_edge(START, "model")
    builder.add_edge("model", END)
    return builder.compile(checkpointer=checkpointer)


def checkpoint_config(user_id: UUID, thread_id: UUID, run_id: UUID) -> dict:
    """Create a server-derived namespace; this is not an authorization check."""
    if not all(isinstance(value, UUID) for value in (user_id, thread_id, run_id)):
        raise ValueError("Checkpoint identifiers must be UUIDs")
    return {
        "configurable": {"thread_id": f"{user_id}:{thread_id}:{run_id}"},
        "recursion_limit": 4,
    }


def invoke_checkpoint_graph(graph, user_id: UUID, thread_id: UUID, run_id: UUID,
                            text: str, invoke_model: Callable[[list[AnyMessage]], str]):
    """Invoke the prototype; callers are responsible for ownership and idempotency."""
    if not isinstance(text, str) or not text.strip() or len(text) > 12000:
        raise ValueError("Invalid input")
    return graph.invoke(
        {"messages": [HumanMessage(content=text)]},
        config=checkpoint_config(user_id, thread_id, run_id),
        context=CheckpointContext(invoke_model=invoke_model),
    )
