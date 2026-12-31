"""User-owned persistent chat threads."""

from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.api.dependencies import enforce_rate_limit, require_user
from app.db.session import pool
from app.services.run_recovery import expire_abandoned_runs

router = APIRouter(prefix="/api/chat/threads", tags=["threads"])


class CreateThread(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(default="New chat", min_length=1, max_length=160)

    @field_validator("title")
    @classmethod
    def normalize_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Title must not be blank")
        return value


class RenameThread(CreateThread):
    revision: int = Field(ge=0)


class CreateMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    content: str = Field(min_length=1, max_length=12000)
    revision: int = Field(ge=0)

    @field_validator("content")
    @classmethod
    def validate_content(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Message must not be blank")
        return value


@router.post("", status_code=201)
def create_thread(body: CreateThread, user: dict = Depends(require_user)):
    enforce_rate_limit(f"thread-create:{user['id']}", 60)
    with pool.connection() as conn:
        row = conn.execute(
            """INSERT INTO chat_threads (id, user_id, created_session_id, title)
               VALUES (%s, %s, %s, %s)
               RETURNING id, title, revision, created_at, updated_at""",
            (uuid4(), user["id"], user["session_id"], body.title),
        ).fetchone()
    return row


@router.get("")
def list_threads(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100000),
    q: Annotated[str, Query(max_length=200)] = "",
    user: dict = Depends(require_user),
):
    query = q.strip()
    with pool.connection() as conn:
        rows = conn.execute(
            """SELECT t.id, t.title, t.revision, t.created_at, t.updated_at
               FROM chat_threads t
               WHERE t.user_id = %s AND (
                   %s = '' OR strpos(lower(t.title), lower(%s)) > 0 OR EXISTS (
                       SELECT 1 FROM chat_messages m
                       WHERE m.thread_id = t.id AND strpos(lower(m.content), lower(%s)) > 0
                   )
               )
               ORDER BY t.updated_at DESC, t.id DESC LIMIT %s OFFSET %s""",
            (user["id"], query, query, query, limit, offset),
        ).fetchall()
    return {"threads": rows}


@router.get("/{thread_id}")
def get_thread(thread_id: UUID, user: dict = Depends(require_user)):
    with pool.connection() as conn:
        row = conn.execute(
            """SELECT id, title, revision, created_at, updated_at FROM chat_threads
               WHERE id = %s AND user_id = %s""",
            (thread_id, user["id"]),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Thread not found.")
    return row


@router.get("/{thread_id}/messages")
def list_messages(
    thread_id: UUID,
    after: int = Query(default=-1, ge=-1),
    limit: int = Query(default=100, ge=1, le=200),
    user: dict = Depends(require_user),
):
    with pool.connection() as conn:
        thread = conn.execute(
            "SELECT revision FROM chat_threads WHERE id = %s AND user_id = %s",
            (thread_id, user["id"]),
        ).fetchone()
        if not thread:
            raise HTTPException(404, "Thread not found.")
        rows = conn.execute(
            """SELECT m.id, m.role, m.content, m.position, m.created_at,
                      EXISTS (
                          SELECT 1 FROM chat_runs r
                          WHERE r.thread_id = m.thread_id AND r.output_message_id = m.id
                            AND r.status = 'cancelled'
                      ) AS stopped
               FROM chat_messages m
               WHERE m.thread_id = %s AND m.position > %s ORDER BY m.position LIMIT %s""",
            (thread_id, after, limit),
        ).fetchall()
    return {"messages": rows, "revision": thread["revision"]}


@router.post("/{thread_id}/messages")
def append_message(thread_id: UUID, body: CreateMessage, user: dict = Depends(require_user)):
    enforce_rate_limit(f"thread-message:{user['id']}", 120)
    with pool.connection() as conn:
        thread = conn.execute(
            "SELECT revision FROM chat_threads WHERE id = %s AND user_id = %s FOR UPDATE",
            (thread_id, user["id"]),
        ).fetchone()
        if not thread:
            raise HTTPException(404, "Thread not found.")
        expire_abandoned_runs(conn, thread_id)
        existing = conn.execute(
            """SELECT id, role, content, position, created_at FROM chat_messages
               WHERE thread_id = %s AND id = %s""",
            (thread_id, body.id),
        ).fetchone()
        if existing:
            if existing["role"] != "user" or existing["content"] != body.content:
                raise HTTPException(409, "Message ID is already in use.")
            return {"message": existing, "revision": thread["revision"]}
        active = conn.execute(
            "SELECT 1 FROM chat_runs WHERE thread_id = %s AND status IN ('queued', 'running')",
            (thread_id,),
        ).fetchone()
        if active:
            raise HTTPException(409, "A run is already active in this thread.")
        if thread["revision"] != body.revision:
            raise HTTPException(409, "Thread changed. Reload and try again.")
        message = conn.execute(
            """INSERT INTO chat_messages (id, thread_id, created_session_id, role, content, position)
               SELECT %s, %s, %s, 'user', %s, COALESCE(MAX(position) + 1, 0)
               FROM chat_messages WHERE thread_id = %s
               RETURNING id, role, content, position, created_at""",
            (body.id, thread_id, user["session_id"], body.content, thread_id),
        ).fetchone()
        updated = conn.execute(
            """UPDATE chat_threads SET revision = revision + 1, updated_at = now()
               WHERE id = %s RETURNING revision""",
            (thread_id,),
        ).fetchone()
    return {"message": message, "revision": updated["revision"]}


@router.patch("/{thread_id}")
def rename_thread(thread_id: UUID, body: RenameThread, user: dict = Depends(require_user)):
    enforce_rate_limit(f"thread-update:{user['id']}", 120)
    with pool.connection() as conn:
        row = conn.execute(
            """UPDATE chat_threads SET title = %s, revision = revision + 1, updated_at = now()
               WHERE id = %s AND user_id = %s AND revision = %s
               RETURNING id, title, revision, created_at, updated_at""",
            (body.title, thread_id, user["id"], body.revision),
        ).fetchone()
        if not row:
            exists = conn.execute(
                "SELECT 1 FROM chat_threads WHERE id = %s AND user_id = %s",
                (thread_id, user["id"]),
            ).fetchone()
            if exists:
                raise HTTPException(409, "Thread changed. Reload and try again.")
            raise HTTPException(404, "Thread not found.")
    return row


@router.delete("/{thread_id}", status_code=204)
def delete_thread(thread_id: UUID, user: dict = Depends(require_user)):
    enforce_rate_limit(f"thread-delete:{user['id']}", 60)
    with pool.connection() as conn:
        row = conn.execute(
            "DELETE FROM chat_threads WHERE id = %s AND user_id = %s RETURNING id",
            (thread_id, user["id"]),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Thread not found.")
    return Response(status_code=204)
