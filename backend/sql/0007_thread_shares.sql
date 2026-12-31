-- 0007_thread_shares: read-only snapshots of a thread's active path (doc 05, 5.4 POST /threads/{id}/share).
-- The snapshot is taken when the link is created, so later edits or deletions of the thread never leak through it.
CREATE TABLE thread_shares (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    token       text NOT NULL UNIQUE,
    thread_id   uuid NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
    user_id     uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title       text NOT NULL,
    snapshot    jsonb NOT NULL,
    expires_at  timestamptz,
    revoked_at  timestamptz,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_thread_shares_thread ON thread_shares (thread_id) WHERE revoked_at IS NULL;
