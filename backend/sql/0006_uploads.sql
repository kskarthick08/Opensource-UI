-- 0006_uploads: chat attachments are uploaded first and referenced by upload_id when the message is sent (doc 05, 5.6).
-- Unattached rows older than 24 h are deleted (row and object) by the worker's cleanup job.
CREATE TABLE uploads (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    object_key  text NOT NULL UNIQUE,
    name        text NOT NULL,
    mime        text NOT NULL,
    size_bytes  bigint NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('image', 'pdf', 'audio', 'code', 'doc')),
    attached_at timestamptz,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_uploads_user ON uploads (user_id, created_at DESC);
CREATE INDEX ix_uploads_unattached ON uploads (created_at) WHERE attached_at IS NULL;
