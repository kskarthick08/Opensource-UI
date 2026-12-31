"""Internal, owner-checked access to checkpoint metadata.

The caller supplies an already configured graph. This module does not initialize
checkpoint tables, expose graph state, or provide an HTTP endpoint.
"""

from datetime import datetime
from uuid import UUID

from app.db.session import pool
from app.services.checkpoint_graph import checkpoint_config

MAX_HISTORY = 50
_ALLOWED_SOURCES = {"input", "loop", "update", "fork"}


class CheckpointRunNotFound(Exception):
    """The requested run does not exist or is not owned by the caller."""


def list_checkpoint_metadata(
    graph, user_id: UUID, thread_id: UUID, run_id: UUID, limit: int = 20
) -> list[dict]:
    """Read bounded checkpoint metadata only while the owned run exists.

    The database ownership check is essential: the checkpoint namespace itself
    is not an authorization mechanism. Holding a shared row lock also prevents
    deletion of the run or its thread while history is being read.
    """
    config = checkpoint_config(user_id, thread_id, run_id)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_HISTORY:
        raise ValueError("Invalid checkpoint history limit")

    with pool.connection() as conn:
        owned = conn.execute(
            """SELECT r.id
               FROM chat_runs r
               JOIN chat_threads t ON t.id = r.thread_id
               WHERE r.id = %s AND r.thread_id = %s AND t.user_id = %s
               FOR SHARE OF r, t""",
            (run_id, thread_id, user_id),
        ).fetchone()
        if not owned:
            raise CheckpointRunNotFound()

        result = []
        for snapshot in graph.get_state_history(config, limit=limit):
            metadata = snapshot.metadata or {}
            configurable = snapshot.config.get("configurable", {})
            checkpoint_id = configurable.get("checkpoint_id")
            if not isinstance(checkpoint_id, str):
                raise ValueError("Invalid checkpoint identifier")
            # Reject malformed IDs rather than leaking arbitrary saver metadata.
            checkpoint_id = str(UUID(checkpoint_id))
            step = metadata.get("step")
            source = metadata.get("source")
            created_at = snapshot.created_at
            if isinstance(created_at, datetime):
                created_at = created_at.isoformat()
            if isinstance(created_at, str) and len(created_at) <= 40:
                try:
                    parsed_created_at = datetime.fromisoformat(created_at)
                    if parsed_created_at.utcoffset() is None:
                        created_at = None
                except ValueError:
                    created_at = None
            else:
                created_at = None
            result.append({
                "checkpoint_id": checkpoint_id,
                "step": step if type(step) is int else None,
                "source": source if isinstance(source, str) and source in _ALLOWED_SOURCES else None,
                "created_at": created_at if isinstance(created_at, str) else None,
            })
        return result
