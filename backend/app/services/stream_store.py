"""Transactional storage for streamed run output.

Callers must authorize the run before invoking these helpers. Every mutation
rechecks thread ownership and run status under the thread lock.
"""

from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from app.db.session import pool

MAX_OUTPUT_CHARS = 12000
MAX_CHUNK_CHARS = 4096


def _lock_active_run(conn, thread_id: UUID, run_id: UUID, user_id: UUID):
    thread = conn.execute(
        "SELECT id FROM chat_threads WHERE id = %s AND user_id = %s FOR UPDATE",
        (thread_id, user_id),
    ).fetchone()
    if thread is None:
        return None
    return conn.execute(
        """SELECT id, created_session_id FROM chat_runs
           WHERE thread_id = %s AND id = %s AND status = 'running'""",
        (thread_id, run_id),
    ).fetchone()


def _append_event(conn, thread_id: UUID, run_id: UUID, kind: str, payload: dict):
    conn.execute(
        """INSERT INTO chat_run_events (thread_id, run_id, sequence, event_type, payload)
           SELECT %s, %s, COALESCE(MAX(sequence) + 1, 0), %s, %s
           FROM chat_run_events WHERE thread_id = %s AND run_id = %s""",
        (thread_id, run_id, kind, Jsonb(payload), thread_id, run_id),
    )


def append_chunk(thread_id: UUID, run_id: UUID, user_id: UUID, text: str) -> bool:
    """Persist a bounded token chunk. False means the run is no longer active."""
    if not isinstance(text, str) or not text or len(text) > MAX_CHUNK_CHARS:
        raise ValueError("Invalid output chunk")
    with pool.connection() as conn:
        if _lock_active_run(conn, thread_id, run_id, user_id) is None:
            return False
        row = conn.execute(
            """SELECT COALESCE(SUM(char_length(payload->>'text')), 0) AS total
               FROM chat_run_events
               WHERE thread_id = %s AND run_id = %s AND event_type = 'token'""",
            (thread_id, run_id),
        ).fetchone()
        if row["total"] + len(text) > MAX_OUTPUT_CHARS:
            raise ValueError("Output limit exceeded")
        _append_event(conn, thread_id, run_id, "token", {"text": text})
        conn.execute(
            "UPDATE chat_runs SET updated_at = now() WHERE thread_id = %s AND id = %s",
            (thread_id, run_id),
        )
    return True


def complete_stream(thread_id: UUID, run_id: UUID, user_id: UUID) -> bool:
    """Atomically save streamed output, complete the run and append its event."""
    with pool.connection() as conn:
        run = _lock_active_run(conn, thread_id, run_id, user_id)
        if run is None:
            return False
        row = conn.execute(
            """SELECT string_agg(payload->>'text', '' ORDER BY sequence) AS text
               FROM chat_run_events
               WHERE thread_id = %s AND run_id = %s AND event_type = 'token'""",
            (thread_id, run_id),
        ).fetchone()
        text = row["text"]
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_OUTPUT_CHARS:
            raise ValueError("Invalid streamed output")
        output_id = uuid4()
        conn.execute(
            """INSERT INTO chat_messages (id, thread_id, created_session_id, role, content, position)
               SELECT %s, %s, %s, 'assistant', %s, COALESCE(MAX(position) + 1, 0)
               FROM chat_messages WHERE thread_id = %s""",
            (output_id, thread_id, run["created_session_id"], text, thread_id),
        )
        conn.execute(
            """UPDATE chat_runs SET status = 'completed', output_message_id = %s, updated_at = now()
               WHERE thread_id = %s AND id = %s""",
            (output_id, thread_id, run_id),
        )
        conn.execute(
            "UPDATE chat_threads SET revision = revision + 1, updated_at = now() WHERE id = %s",
            (thread_id,),
        )
        _append_event(conn, thread_id, run_id, "completed", {"output_message_id": str(output_id)})
    return True


def fail_stream(thread_id: UUID, run_id: UUID, user_id: UUID) -> bool:
    """Record a generic failure without disclosing upstream errors."""
    with pool.connection() as conn:
        if _lock_active_run(conn, thread_id, run_id, user_id) is None:
            return False
        conn.execute(
            """UPDATE chat_runs SET status = 'failed', error_code = 'provider_failed', updated_at = now()
               WHERE thread_id = %s AND id = %s""",
            (thread_id, run_id),
        )
        _append_event(conn, thread_id, run_id, "failed", {})
    return True
