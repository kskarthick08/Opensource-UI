"""Run one graph execution and always persist what the user saw (doc 03, 3.10 and 3.12).

A run can pause on interrupt() (tool approval). The paused message stays `streaming` with finish_reason
`interrupt`; `resume_graph` continues it from the checkpoint with Command(resume=...). Everything a resume needs
(model, sampling, tools, collections, persona) lives in graph state as `run_params`, not in process memory.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from langgraph.types import Command

from app.agents.citations import strip_unregistered
from app.agents.context import RunContext
from app.agents.state import initial_state
from app.core.deps import Deps
from app.db.repo import messages as msgs
from app.db.repo import threads as thr
from app.mcp import registry as mcp_registry
from app.mcp.client import RunCounters, ServerSpec, build_mcp_toolset
from app.mcp.tokens import sign_tool_token
from app.stream.mapper import map_events
from app.stream.run import Run
from app.stream.turns import history_to_messages

log = logging.getLogger("moa.runner")


def classify(exc: BaseException) -> dict[str, Any]:
    """Map an exception to the terminal `error` event payload (doc 03, 3.12). Matches by class name, no imports."""
    names = {c.__name__ for c in type(exc).__mro__}
    text = str(exc).lower()
    if "ResourceExhausted" in names or "TooManyRequests" in names:
        return {"code": "rate_limited", "message": "The model is busy. Try again shortly.", "retryable": True}
    if names & {"ServiceUnavailable", "DeadlineExceeded", "InternalServerError", "GatewayTimeout", "ConnectError"}:
        return {"code": "upstream_unavailable", "message": "The model service is unavailable.", "retryable": True}
    if "InvalidArgument" in names and "token" in text:
        return {"code": "context_too_long", "message": "The conversation is too long for this model.",
                "retryable": False}
    if names & {"PermissionDenied", "Unauthenticated", "GoogleAuthError", "DefaultCredentialsError"}:
        return {"code": "llm_auth", "message": "The model service rejected our credentials.", "retryable": False}
    if "GraphRecursionError" in names:
        return {"code": "loop_limit", "message": "The agent hit its step limit.", "retryable": False}
    return {"code": "internal", "message": "Something went wrong.", "retryable": False}


async def persist(deps: Deps, run: Run, status: str, finish: str | None, error: str | None) -> None:
    """Write the accumulator to the assistant row, and the active leaf for completed runs."""
    snap = run.acc.snapshot()
    if run.ctx is not None:
        snap["content"] = strip_unregistered(snap["content"], run.ctx.citations.valid_numbers())
        run.acc.content = snap["content"]
    async with deps.pool.connection() as conn:
        await msgs.persist_run(conn, run.message_id, snap, status, finish, error)
        if status == "complete":
            await thr.set_active_leaf(conn, run.thread_id, run.message_id)


def persona_state(persona: dict[str, Any] | None) -> dict[str, Any] | None:
    """Minimal JSON-safe persona for graph state (no UUIDs or datetimes, so checkpoints stay serializable)."""
    if not persona:
        return None
    num = lambda v: float(v) if v is not None else None  # noqa: E731 - numeric columns arrive as Decimal
    return {
        "name": persona["name"], "system_prompt": persona.get("system_prompt") or "",
        "temperature": num(persona.get("temperature")), "top_p": num(persona.get("top_p")),
        "max_tokens": persona.get("max_tokens"),
    }


def build_params(
    model_upstream: str | None, body: Any, persona: dict[str, Any] | None, p_state: dict[str, Any] | None
) -> dict[str, Any]:
    """JSON-safe run parameters, stored in graph state so a resume can rebuild the run context."""
    return {
        "upstream_name": model_upstream,
        "sampling": {
            "temperature": body.temperature if body.temperature is not None else (p_state or {}).get("temperature"),
            "top_p": body.top_p if body.top_p is not None else (p_state or {}).get("top_p"),
            "max_tokens": (p_state or {}).get("max_tokens"),
        },
        "tools": sorted({*body.tools, *((persona or {}).get("enabled_tools") or [])}),
        "collection_ids": [str(c) for c in body.collection_ids],
        "mcp_exclude": list(body.mcp_exclude),
        "persona_id": str(persona["id"]) if persona and persona.get("id") else None,
    }


def make_ctx(deps: Deps, run: Run, params: dict[str, Any]) -> RunContext:
    return RunContext(
        llm_factory=lambda role, state: deps.llm_factory(
            role, {**state, "upstream_name": params["upstream_name"], **params["sampling"]}),
        cancel=run.cancel_event,
    )


async def attach_toolset(deps: Deps, ctx: RunContext, run: Run, user_id: str, params: dict[str, Any]) -> None:
    """Build this run's MCP toolset. Any failure degrades to plain chat: tools are never required to answer."""
    try:
        async with deps.pool.connection() as conn:
            specs = await mcp_registry.resolve_specs(
                conn, user_id=user_id, persona_id=params.get("persona_id"), fernet_key=deps.fernet_key,
                tools=params["tools"], collection_ids=params["collection_ids"], exclude=params["mcp_exclude"],
                supports_tools=await mcp_registry.model_supports_tools(conn, params["upstream_name"]),
            )
        if not specs:
            return
        token = sign_tool_token(deps.tool_token_secret, sub=user_id, run=run.message_id,
                                cols=params["collection_ids"])

        async def audit(spec: ServerSpec, tool: str, status: str, ms: int, args: Any) -> None:
            async with deps.pool.connection() as conn:
                await mcp_registry.log_call(conn, user_id=user_id, message_id=run.message_id,
                                            server=spec, tool=tool, status=status, duration_ms=ms, args=args)

        async def unreachable(spec: ServerSpec, reason: str) -> None:
            async with deps.pool.connection() as conn:
                await mcp_registry.mark_status(conn, spec.id, "unreachable", reason)

        ctx.toolset = await build_mcp_toolset(specs, token, audit=audit, on_unreachable=unreachable,
                                              counters=RunCounters())
        from app.artifacts import ArtifactService  # tool-produced files become artifacts owned by this user

        ctx.extras.setdefault("artifacts", ArtifactService(user_id))
    except Exception:  # noqa: BLE001
        log.exception("could not build MCP toolset, continuing as plain chat message_id=%s", run.message_id)
        ctx.toolset = None


async def seed_from_row(run: Run, ctx: RunContext, row: dict[str, Any]) -> None:
    """Restore what the paused run had already shown, so the resumed run extends it instead of replacing it."""
    acc = run.acc
    acc.content = row.get("content") or ""
    acc.thinking = row.get("thinking_content") or ""
    acc.agent_steps = {s["id"]: s for s in (row.get("agent_steps") or [])}
    acc.mcp_calls = {c["id"]: c for c in (row.get("mcp_tool_calls") or [])}
    acc.artifacts = {a["id"]: a for a in (row.get("artifacts") or [])}
    acc.usage.update({k: v for k, v in (row.get("usage") or {}).items() if k in acc.usage})
    for cite in sorted(row.get("citations") or [], key=lambda c: c["n"]):
        ctx.citations.register(**{k: v for k, v in cite.items() if k != "n"})  # same order, so same numbers
        acc.citations[cite["n"]] = cite


# ---- run entrypoints ----


async def _execute(deps: Deps, run: Run, ctx: RunContext, inputs: Any, config: dict[str, Any],
                   user_id: str, params: dict[str, Any]) -> None:
    status, finish, error = "complete", "stop", None

    # ── Langfuse callback (phase 5 — NTT parity) ────────────────────────────
    try:
        from app.api.traces import build_langfuse_handler, create_agent_run, complete_agent_run
        from app.core.config import get_settings
        settings = get_settings()
        langfuse_handler = build_langfuse_handler(
            settings,
            session_id=run.thread_id,
            user_id=user_id,
            trace_name=f"chat_turn_{str(run.message_id)[:8]}",
        )
        if langfuse_handler:
            config.setdefault("callbacks", []).append(langfuse_handler)
    except Exception:
        langfuse_handler = None

    # ── Agent run record (phase 5) ───────────────────────────────────────────
    agent_run_id = None
    try:
        from app.api.traces import create_agent_run
        async with deps.pool.connection() as conn:
            agent_run_id = await create_agent_run(conn, thread_id=run.thread_id, user_id=user_id,
                                                   run_id=str(run.message_id))
    except Exception:
        pass

    try:
        await attach_toolset(deps, ctx, run, user_id, params)
        await map_events(deps.graph, inputs, config, "none", run.out, run.acc)
        if run.acc.interrupted:
            status, finish = "streaming", "interrupt"  # paused for the user: not terminal
    except asyncio.CancelledError:
        status, finish = "aborted", "aborted"
        raise
    except Exception as exc:  # noqa: BLE001 - every failure must end in a persisted, classified state
        status, finish, run.error_payload = "error", "error", classify(exc)
        error = run.error_payload["code"]
        log.exception("run failed message_id=%s", run.message_id)
    finally:
        run.active_leaf_id = run.message_id
        try:
            await asyncio.shield(persist(deps, run, status, finish, error))
        except Exception:  # noqa: BLE001
            log.exception("persist failed message_id=%s", run.message_id)

        # ── Complete agent run record ────────────────────────────────────────
        if agent_run_id:
            try:
                from app.api.traces import complete_agent_run
                langfuse_trace_id = None
                if langfuse_handler and hasattr(langfuse_handler, "trace_id"):
                    langfuse_trace_id = getattr(langfuse_handler, "trace_id", None)
                async with deps.pool.connection() as conn:
                    await complete_agent_run(conn, agent_run_id,
                                             status=status if status != "streaming" else "interrupted",
                                             langfuse_trace_id=langfuse_trace_id)
            except Exception:
                pass

        # ── Token usage logging (phase 5) ────────────────────────────────────
        try:
            from app.api.usage import log_token_usage
            usage = run.acc.snapshot().get("usage") or {}
            if usage.get("prompt_tokens") or usage.get("completion_tokens"):
                async with deps.pool.connection() as conn:
                    await log_token_usage(
                        conn,
                        user_id=user_id,
                        thread_id=run.thread_id,
                        model_id=params.get("upstream_name") or "unknown",
                        provider="google_vertex" if (params.get("upstream_name") or "").startswith("gemini") else "unknown",
                        prompt_tokens=int(usage.get("prompt_tokens") or 0),
                        completion_tokens=int(usage.get("completion_tokens") or 0),
                        node_name="synthesizer",
                    )
        except Exception:
            pass

        run.finish(status, finish, run.error_payload)
        if status == "complete" and deps.queue is not None:
            # After finish(): the stream is already closed, so background work never adds latency.
            await deps.queue.enqueue("memory_extract", run.message_id)
            await deps.queue.enqueue("generate_title", run.thread_id)


async def run_graph(deps: Deps, history: list[dict[str, Any]], thread: dict[str, Any],
                    user: dict[str, Any], model_upstream: str | None, body: Any, run: Run,
                    persona: dict[str, Any] | None = None, memories: list[str] | None = None) -> None:
    p_state = persona_state(persona)
    from app.api.knowledge import allowed_collection_ids  # lazy: keeps the stream package free of API imports

    async with deps.pool.connection() as conn:
        cols = await allowed_collection_ids(
            conn, user["id"], body.collection_ids, persona["id"] if persona and persona.get("id") else None)
    params = build_params(model_upstream, body, persona, p_state)
    params["collection_ids"] = cols  # never the client's list: it decides the token's `cols` claim
    ctx = make_ctx(deps, run, params)
    run.ctx = ctx
    config = {"configurable": {"thread_id": run.message_id, "ctx": ctx}, "recursion_limit": 60}
    inputs = initial_state(
        messages=history_to_messages(history), user_id=str(user["id"]), thread_id=str(thread["id"]),
        assistant_message_id=run.message_id, model=body.model or thread.get("model") or "",
        is_temporary=bool(thread["is_temporary"]), enabled_modes=list(body.tools),
        persona=p_state, memories=list(memories or []), run_params=params,
        collection_ids=params["collection_ids"],
    )
    await _execute(deps, run, ctx, inputs, config, str(user["id"]), params)


async def resume_graph(deps: Deps, run: Run, row: dict[str, Any], user_id: str, thread_id: str, value: Any) -> None:
    """Continue a run paused on interrupt(). Parameters come from the checkpoint, so a restart loses nothing."""
    config: dict[str, Any] = {"configurable": {"thread_id": run.message_id}, "recursion_limit": 60}
    try:
        snapshot = await deps.graph.aget_state(config)
        params = (snapshot.values or {}).get("run_params")
        if not params:
            raise RuntimeError("no checkpoint to resume")
    except Exception as exc:  # noqa: BLE001
        run.error_payload = {"code": "resume_failed", "message": "This request can no longer be resumed.",
                             "retryable": False}
        log.warning("resume failed message_id=%s: %s", run.message_id, exc)
        try:
            await asyncio.shield(persist(deps, run, "error", "error", "resume_failed"))
        finally:
            run.finish("error", "error", run.error_payload)
        return
    ctx = make_ctx(deps, run, params)
    run.ctx = ctx
    config["configurable"]["ctx"] = ctx
    await seed_from_row(run, ctx, row)
    await _execute(deps, run, ctx, Command(resume=value), config, user_id, params)
