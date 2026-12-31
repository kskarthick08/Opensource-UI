"""Create one chat turn in the message tree (doc 05, 5.5): send, edit and regenerate.

Runs inside the caller's transaction. Returns the new rows plus the history (root-to-user-message path).
"""
from __future__ import annotations

from typing import Any

import psycopg
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage

from app.api.schemas import SendMessageIn
from app.core.errors import ApiError
from app.db.repo import messages as msgs
from app.db.repo import threads as thr
from app.services.attachments import resolve_attachments


class TurnError(ApiError):
    """A turn could not be created (not found, invalid mode). Rendered by the ApiError handler."""


async def _message_in_thread(
    conn: psycopg.AsyncConnection[Any], message_id: Any, thread_id: Any
) -> dict[str, Any]:
    row = await msgs.get_message(conn, message_id)
    if not row or str(row["thread_id"]) != str(thread_id):
        raise TurnError(404, "not_found", "Message not found in this thread")
    return row


async def create_turn(
    conn: psycopg.AsyncConnection[Any], user: dict[str, Any], thread_id: str, body: SendMessageIn
) -> tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """Return (thread, user_msg_or_None, user_node, assistant_msg, history_rows).

    `user_node` is the user message the assistant answers (new for send/edit, existing for regenerate).
    """
    if thread_id == "new":
        thread = await thr.create_thread(
            conn, user["id"], persona_id=body.persona_id, model=body.model, is_temporary=body.is_temporary
        )
    else:
        thread = await thr.get_owned_thread(conn, user["id"], thread_id, for_update=True)  # type: ignore[assignment]
        if thread is None:
            raise TurnError(404, "not_found", "Thread not found")

    tid = thread["id"]
    new_user_msg: dict[str, Any] | None = None

    if body.mode == "regenerate":
        if not body.parent_id:
            raise TurnError(422, "validation_error", "regenerate requires parent_id (the user message)")
        user_node = await _message_in_thread(conn, body.parent_id, tid)
        if user_node["role"] != "user":
            raise TurnError(422, "validation_error", "parent_id must be a user message")
    else:
        if not body.content.strip() and not body.attachments:
            raise TurnError(422, "validation_error", "content is required")
        if body.mode == "edit":
            if not body.edit_of:
                raise TurnError(422, "validation_error", "edit requires edit_of")
            original = await _message_in_thread(conn, body.edit_of, tid)
            if original["role"] != "user":
                raise TurnError(422, "validation_error", "edit_of must be a user message")
            parent_id = original["parent_id"]  # the edit becomes a sibling of the original
        elif body.parent_id:
            await _message_in_thread(conn, body.parent_id, tid)
            parent_id = body.parent_id
        else:
            parent_id = thread["active_leaf_id"]
        attachments = await resolve_attachments(conn, user["id"], body.attachments)  # 422 on foreign/used uploads
        new_user_msg = await msgs.add_child(
            conn, thread_id=tid, parent_id=parent_id, role="user", content=body.content,
            attachments=attachments,
        )
        user_node = new_user_msg

    model = body.model or thread.get("model")
    asst = await msgs.add_child(
        conn, thread_id=tid, parent_id=user_node["id"], role="assistant", model=model, status="streaming"
    )
    await conn.execute(
        "UPDATE threads SET active_leaf_id = %s, model = COALESCE(%s, model), updated_at = now() WHERE id = %s",
        (asst["id"], model, tid),
    )
    history = await msgs.load_active_path(conn, tid, user_node["id"])
    return thread, new_user_msg, user_node, asst, history


def history_to_messages(rows: list[dict[str, Any]]) -> list[AnyMessage]:
    """Root-to-leaf rows to LangChain messages. Failed or empty assistant turns are skipped."""
    out: list[AnyMessage] = []
    for r in rows:
        if r["role"] == "user":
            parts = r.get("media_parts")
            if parts:  # images (vision models) and inlined text files
                out.append(HumanMessage(content=[{"type": "text", "text": r["content"] or "(see attachments)"}, *parts]))
            else:
                out.append(HumanMessage(content=r["content"]))
        elif r["role"] == "assistant" and r["status"] in ("complete", "aborted") and r["content"]:
            out.append(AIMessage(content=r["content"]))
    return out
