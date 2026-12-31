"""Persisted chat turns and run status."""

import asyncio
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.api.dependencies import enforce_rate_limit, require_user
from app.api.routes.llm import GenerationProvider, GenerationRequest, Message, generate_response, vertex_allowed
from app.db.session import pool
from app.services.chat_graph import generate_graph
from app.services.run_recovery import expire_abandoned_runs
from app.services.llm import VERTEX_MODEL, stream_vertex_async
from app.services.stream_executor import execute_stream
from app.services.stream_store import append_chunk, complete_stream, fail_stream

router = APIRouter(prefix="/api/chat/threads", tags=["chat runs"])


class TurnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: UUID
    message_id: UUID
    revision: int = Field(ge=0)
    provider: GenerationProvider
    model: str = Field(min_length=1, max_length=128)
    content: str = Field(min_length=1, max_length=12000)

    @field_validator("content")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Message must not be blank")
        return value


def _run(conn, thread_id: UUID, run_id: UUID):
    return conn.execute(
        """SELECT id, input_message_id, output_message_id, provider, model, status,
                  error_code, created_at, updated_at
           FROM chat_runs WHERE thread_id = %s AND id = %s""",
        (thread_id, run_id),
    ).fetchone()


@router.get("/{thread_id}/runs/{run_id}")
def get_run(thread_id: UUID, run_id: UUID, user: dict = Depends(require_user)):
    with pool.connection() as conn:
        owner = conn.execute(
            "SELECT 1 FROM chat_threads WHERE id = %s AND user_id = %s FOR UPDATE",
            (thread_id, user["id"]),
        ).fetchone()
        if not owner:
            raise HTTPException(404, "Run not found.")
        expire_abandoned_runs(conn, thread_id)
        run = _run(conn, thread_id, run_id)
        if not run:
            raise HTTPException(404, "Run not found.")
        events = conn.execute(
            """SELECT sequence, event_type, payload, created_at FROM chat_run_events
               WHERE thread_id = %s AND run_id = %s ORDER BY sequence LIMIT 100""",
            (thread_id, run_id),
        ).fetchall()
    return {"run": run, "events": events}


@router.get("/{thread_id}/runs/{run_id}/events")
def list_run_events(
    thread_id: UUID,
    run_id: UUID,
    after: int = Query(default=-1, ge=-1),
    limit: int = Query(default=100, ge=1, le=200),
    user: dict = Depends(require_user),
):
    """Replay persisted events belonging to the authenticated user."""
    with pool.connection() as conn:
        run = conn.execute(
            """SELECT 1 FROM chat_runs r
               JOIN chat_threads t ON t.id = r.thread_id
               WHERE r.thread_id = %s AND r.id = %s AND t.user_id = %s""",
            (thread_id, run_id, user["id"]),
        ).fetchone()
        if not run:
            raise HTTPException(404, "Run not found.")
        rows = conn.execute(
            """SELECT sequence, event_type, payload, created_at
               FROM chat_run_events
               WHERE thread_id = %s AND run_id = %s AND sequence > %s
               ORDER BY sequence LIMIT %s""",
            (thread_id, run_id, after, limit + 1),
        ).fetchall()
    page = rows[:limit]
    return {
        "events": page,
        "next_after": page[-1]["sequence"] if len(rows) > limit else None,
    }


@router.post("/{thread_id}/runs/{run_id}/cancel")
def cancel_run(thread_id: UUID, run_id: UUID, user: dict = Depends(require_user)):
    """Cancel an owned run without claiming to interrupt a synchronous provider call."""
    enforce_rate_limit(f"chat-cancel:{user['id']}", 60)
    with pool.connection() as conn:
        thread = conn.execute(
            "SELECT id FROM chat_threads WHERE id = %s AND user_id = %s FOR UPDATE",
            (thread_id, user["id"]),
        ).fetchone()
        if not thread:
            raise HTTPException(404, "Run not found.")
        run = conn.execute(
            """UPDATE chat_runs SET status = 'cancelled', updated_at = now()
               WHERE thread_id = %s AND id = %s AND status IN ('queued', 'running')
               RETURNING id, created_session_id""",
            (thread_id, run_id),
        ).fetchone()
        if run:
            partial = conn.execute(
                """SELECT string_agg(payload->>'text', '' ORDER BY sequence) AS text
                   FROM chat_run_events
                   WHERE thread_id = %s AND run_id = %s AND event_type = 'token'""",
                (thread_id, run_id),
            ).fetchone()["text"]
            if partial and partial.strip():
                output_id = uuid4()
                conn.execute(
                    """INSERT INTO chat_messages
                       (id, thread_id, created_session_id, role, content, position)
                       SELECT %s, %s, %s, 'assistant', %s, COALESCE(MAX(position) + 1, 0)
                       FROM chat_messages WHERE thread_id = %s""",
                    (output_id, thread_id, run["created_session_id"], partial, thread_id),
                )
                conn.execute(
                    "UPDATE chat_runs SET output_message_id = %s WHERE thread_id = %s AND id = %s",
                    (output_id, thread_id, run_id),
                )
                conn.execute(
                    """UPDATE chat_threads SET revision = revision + 1, updated_at = now()
                       WHERE id = %s""",
                    (thread_id,),
                )
            conn.execute(
                """INSERT INTO chat_run_events (thread_id, run_id, sequence, event_type)
                   SELECT %s, %s, COALESCE(MAX(sequence) + 1, 0), 'cancelled'
                   FROM chat_run_events WHERE thread_id = %s AND run_id = %s""",
                (thread_id, run_id, thread_id, run_id),
            )
        current = _run(conn, thread_id, run_id)
        if not current:
            raise HTTPException(404, "Run not found.")
    return {"run": current}


def prepare_turn(thread_id: UUID, body: TurnRequest, user: dict):
    """Create a run transactionally or return its existing idempotent result."""
    with pool.connection() as conn:
        thread = conn.execute(
            "SELECT revision FROM chat_threads WHERE id = %s AND user_id = %s FOR UPDATE",
            (thread_id, user["id"]),
        ).fetchone()
        if not thread:
            raise HTTPException(404, "Thread not found.")

        expire_abandoned_runs(conn, thread_id)
        existing = _run(conn, thread_id, body.run_id)
        if existing:
            original = conn.execute(
                "SELECT content FROM chat_messages WHERE thread_id = %s AND id = %s",
                (thread_id, existing["input_message_id"]),
            ).fetchone()
            if (existing["input_message_id"] != body.message_id or
                    existing["provider"] != body.provider or existing["model"] != body.model or
                    not original or original["content"] != body.content):
                raise HTTPException(409, "Run ID is already in use.")
            return {"run": existing, "revision": thread["revision"]}, None

        if thread["revision"] != body.revision:
            raise HTTPException(409, "Thread changed. Reload and try again.")
        if conn.execute(
            "SELECT 1 FROM chat_runs WHERE thread_id = %s AND status IN ('queued', 'running')",
            (thread_id,),
        ).fetchone():
            raise HTTPException(409, "A run is already active in this thread.")
        if conn.execute(
            "SELECT 1 FROM chat_messages WHERE thread_id = %s AND id = %s",
            (thread_id, body.message_id),
        ).fetchone():
            raise HTTPException(409, "Message ID is already in use.")

        # Use only complete previous turns, avoiding orphaned messages from failed runs.
        pairs = conn.execute(
            """SELECT input.content AS input_text, output.content AS output_text
               FROM chat_runs r
               JOIN chat_messages input ON input.thread_id = r.thread_id AND input.id = r.input_message_id
               JOIN chat_messages output ON output.thread_id = r.thread_id AND output.id = r.output_message_id
               WHERE r.thread_id = %s AND r.status = 'completed'
               ORDER BY input.position DESC LIMIT 14""",
            (thread_id,),
        ).fetchall()
        selected = []
        size = len(body.content)
        for pair in pairs:
            pair_size = len(pair["input_text"]) + len(pair["output_text"])
            if size + pair_size > 60000:
                break
            selected.append(pair)
            size += pair_size
        messages = []
        for pair in reversed(selected):
            messages.extend([
                Message(role="user", content=pair["input_text"]),
                Message(role="assistant", content=pair["output_text"]),
            ])
        messages.append(Message(role="user", content=body.content))

        conn.execute(
            """INSERT INTO chat_messages (id, thread_id, created_session_id, role, content, position)
               SELECT %s, %s, %s, 'user', %s, COALESCE(MAX(position) + 1, 0)
               FROM chat_messages WHERE thread_id = %s""",
            (body.message_id, thread_id, user["session_id"], body.content, thread_id),
        )
        conn.execute(
            """INSERT INTO chat_runs
               (id, thread_id, created_session_id, input_message_id, provider, model, status)
               VALUES (%s, %s, %s, %s, %s, %s, 'running')""",
            (body.run_id, thread_id, user["session_id"], body.message_id, body.provider, body.model),
        )
        conn.execute(
            """INSERT INTO chat_run_events (thread_id, run_id, sequence, event_type)
               VALUES (%s, %s, 0, 'started')""",
            (thread_id, body.run_id),
        )
        conn.execute(
            "UPDATE chat_threads SET revision = revision + 1, updated_at = now() WHERE id = %s",
            (thread_id,),
        )
    return None, messages


@router.post("/{thread_id}/turns/stream", status_code=202)
async def start_stream_turn(
    thread_id: UUID,
    body: TurnRequest,
    request: Request,
    user: dict = Depends(require_user),
):
    """Start a development-only Vertex stream whose events can be replayed."""
    if body.provider != "vertex_dev" or body.model != VERTEX_MODEL or not vertex_allowed(user):
        raise HTTPException(403, "Vertex development access is not available.")
    await asyncio.to_thread(enforce_rate_limit, f"chat-turn:{user['id']}", 20)
    existing, messages = await asyncio.to_thread(prepare_turn, thread_id, body, user)
    if existing is not None:
        return existing
    work = execute_stream(
        thread_id, body.run_id, user["id"],
        [message.model_dump() for message in messages],
        stream_vertex_async,
    )
    if not request.app.state.stream_tasks.start(work):
        await asyncio.to_thread(fail_stream, thread_id, body.run_id, user["id"])
        raise HTTPException(503, "Streaming capacity is unavailable.")
    return {"run": {"id": body.run_id, "status": "running"}, "revision": body.revision + 1}


@router.post("/{thread_id}/turns/agent")
def create_agent_turn(
    thread_id: UUID,
    body: TurnRequest,
    user: dict = Depends(require_user),
):
    """Run the read-only agent for the explicitly enabled development user."""
    if body.provider != "vertex_dev" or body.model != VERTEX_MODEL or not vertex_allowed(user):
        raise HTTPException(403, "Vertex development access is not available.")
    enforce_rate_limit(f"chat-turn:{user['id']}", 20)
    existing, messages = prepare_turn(thread_id, body, user)
    if existing is not None:
        return existing

    model = None
    try:
        import google.auth
        from langchain_core.messages import AIMessage, HumanMessage

        from app.services.react_graph import run_agent
        from app.services.vertex_agent import VertexAgentModel

        credentials, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        model = VertexAgentModel(credentials)
        history = [
            HumanMessage(content=message.content) if message.role == "user"
            else AIMessage(content=message.content)
            for message in messages
        ]
        result = run_agent(history, model)
        final = result["messages"][-1]
        if not isinstance(final, AIMessage) or not isinstance(final.content, str):
            raise ValueError("Invalid agent response")
        text = final.content
        if not text.strip() or len(text) > 12000:
            raise ValueError("Invalid agent response")
        for offset in range(0, len(text), 4096):
            if not append_chunk(thread_id, body.run_id, user["id"], text[offset:offset + 4096]):
                return JSONResponse(
                    status_code=409,
                    content={"error": {"code": "run_inactive", "message": "Run is no longer active."}},
                )
        if not complete_stream(thread_id, body.run_id, user["id"]):
            return JSONResponse(
                status_code=409,
                content={"error": {"code": "run_inactive", "message": "Run is no longer active."}},
            )
    except Exception:
        fail_stream(thread_id, body.run_id, user["id"])
        raise HTTPException(502, "Agent request failed. Check Vertex configuration.") from None
    finally:
        if model is not None:
            model.close()

    with pool.connection() as conn:
        thread = conn.execute(
            "SELECT revision FROM chat_threads WHERE id = %s AND user_id = %s",
            (thread_id, user["id"]),
        ).fetchone()
        run = _run(conn, thread_id, body.run_id)
    if not thread or not run:
        raise HTTPException(404, "Run not found.")
    return {"run": run, "revision": thread["revision"]}


@router.post("/{thread_id}/turns")
def create_turn(
    thread_id: UUID,
    body: TurnRequest,
    request: Request,
    user: dict = Depends(require_user),
):
    enforce_rate_limit(f"chat-turn:{user['id']}", 20)
    existing, messages = prepare_turn(thread_id, body, user)
    if existing is not None:
        return existing

    try:
        def invoke_provider(graph_messages: list[dict[str, str]]) -> str:
            result = generate_response(
                GenerationRequest(
                    provider=body.provider,
                    model=body.model,
                    messages=[Message(**message) for message in graph_messages],
                ),
                request,
                user,
            )
            return result["text"]

        text = generate_graph([message.model_dump() for message in messages], invoke_provider)
        if not isinstance(text, str) or not text.strip() or len(text) > 12000:
            raise ValueError("Invalid provider response")
    except Exception:
        with pool.connection() as conn:
            run = conn.execute(
                """UPDATE chat_runs SET status = 'failed', error_code = 'provider_failed', updated_at = now()
                   WHERE thread_id = %s AND id = %s AND status = 'running' RETURNING id""",
                (thread_id, body.run_id),
            ).fetchone()
            if run:
                conn.execute(
                    """INSERT INTO chat_run_events (thread_id, run_id, sequence, event_type)
                       VALUES (%s, %s, 1, 'failed')""",
                    (thread_id, body.run_id),
                )
        raise HTTPException(502, "Generation failed. Check the selected provider and try again.") from None

    with pool.connection() as conn:
        thread = conn.execute(
            "SELECT revision FROM chat_threads WHERE id = %s AND user_id = %s FOR UPDATE",
            (thread_id, user["id"]),
        ).fetchone()
        if not thread:
            raise HTTPException(404, "Thread not found.")
        expire_abandoned_runs(conn, thread_id)
        current = _run(conn, thread_id, body.run_id)
        if not current or current["status"] != "running":
            return JSONResponse(
                status_code=409,
                content={"error": {"code": "run_inactive", "message": "Run is no longer active."}},
            )
        output_id = uuid4()
        conn.execute(
            """INSERT INTO chat_messages (id, thread_id, created_session_id, role, content, position)
               SELECT %s, %s, %s, 'assistant', %s, COALESCE(MAX(position) + 1, 0)
               FROM chat_messages WHERE thread_id = %s""",
            (output_id, thread_id, user["session_id"], text, thread_id),
        )
        conn.execute(
            """UPDATE chat_runs SET status = 'completed', output_message_id = %s, updated_at = now()
               WHERE thread_id = %s AND id = %s AND status = 'running'""",
            (output_id, thread_id, body.run_id),
        )
        conn.execute(
            """INSERT INTO chat_run_events (thread_id, run_id, sequence, event_type)
               VALUES (%s, %s, 1, 'completed')""",
            (thread_id, body.run_id),
        )
        revision = conn.execute(
            """UPDATE chat_threads SET revision = revision + 1, updated_at = now()
               WHERE id = %s RETURNING revision""",
            (thread_id,),
        ).fetchone()["revision"]
        run = _run(conn, thread_id, body.run_id)
    return {"run": run, "revision": revision}
