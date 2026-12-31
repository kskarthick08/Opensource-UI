"""Recover abandoned synchronous chat runs while holding the thread row lock."""


def expire_abandoned_runs(conn, thread_id) -> None:
    """Fence runs older than five minutes; do not retry provider requests."""
    rows = conn.execute(
        """UPDATE chat_runs
           SET status = 'failed', error_code = 'run_expired', updated_at = now()
           WHERE thread_id = %s AND status IN ('queued', 'running')
             AND updated_at < now() - interval '5 minutes'
           RETURNING id""",
        (thread_id,),
    ).fetchall()
    for row in rows:
        conn.execute(
            """INSERT INTO chat_run_events (thread_id, run_id, sequence, event_type)
               SELECT %s, %s, COALESCE(MAX(sequence) + 1, 0), 'expired'
               FROM chat_run_events WHERE thread_id = %s AND run_id = %s""",
            (thread_id, row["id"], thread_id, row["id"]),
        )
