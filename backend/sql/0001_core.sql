-- 0001_core: extensions, enums, identity, personas, memories, threads, message tree.
-- Plain SQL applied by backend/app/db/migrate.py (no ORM, no Alembic). Source of truth: docs/02-database-schema.md

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS citext;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TYPE user_role       AS ENUM ('admin', 'user');
CREATE TYPE message_role    AS ENUM ('system', 'user', 'assistant', 'tool');
CREATE TYPE message_status  AS ENUM ('streaming', 'complete', 'aborted', 'error');
CREATE TYPE document_status AS ENUM ('queued', 'processing', 'ready', 'failed');
CREATE TYPE visibility      AS ENUM ('private', 'shared', 'public');

-- ---- identity ---------------------------------------------------------------
CREATE TABLE users (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email          citext NOT NULL UNIQUE,
    display_name   text NOT NULL,
    password_hash  text NOT NULL,
    role           user_role NOT NULL DEFAULT 'user',
    is_active      boolean NOT NULL DEFAULT true,
    avatar_url     text,
    settings       jsonb NOT NULL DEFAULT '{}'::jsonb,
    last_login_at  timestamptz,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE refresh_tokens (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id      uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    family_id    uuid NOT NULL,
    token_hash   bytea NOT NULL UNIQUE,
    expires_at   timestamptz NOT NULL,
    rotated_at   timestamptz,
    revoked_at   timestamptz,
    user_agent   text,
    ip           inet,
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_refresh_tokens_user   ON refresh_tokens (user_id);
CREATE INDEX ix_refresh_tokens_family ON refresh_tokens (family_id);

-- ---- personas and memory ----------------------------------------------------
CREATE TABLE personas (
    id                     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id               uuid REFERENCES users(id) ON DELETE CASCADE,
    name                   text NOT NULL,
    description            text NOT NULL DEFAULT '',
    icon                   text,
    system_prompt          text NOT NULL DEFAULT '',
    default_model          text,
    temperature            numeric(3,2) CHECK (temperature BETWEEN 0 AND 2),
    top_p                  numeric(3,2) CHECK (top_p BETWEEN 0 AND 1),
    max_tokens             integer CHECK (max_tokens > 0),
    enabled_tools          text[] NOT NULL DEFAULT '{}',
    conversation_starters  jsonb NOT NULL DEFAULT '[]'::jsonb,
    visibility             visibility NOT NULL DEFAULT 'private',
    created_at             timestamptz NOT NULL DEFAULT now(),
    updated_at             timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_personas_owner      ON personas (owner_id);
CREATE INDEX ix_personas_visibility ON personas (visibility) WHERE visibility <> 'private';

CREATE TABLE user_memories (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id            uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    content            text NOT NULL,
    category           text NOT NULL DEFAULT 'general',
    content_hash       bytea NOT NULL,
    embedding          vector(768),            -- Vertex AI text-embedding-005 (768-d). Changing model = new column + re-embed
    is_enabled         boolean NOT NULL DEFAULT true,
    source_thread_id   uuid,
    source_message_id  uuid,
    created_at         timestamptz NOT NULL DEFAULT now(),
    updated_at         timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, content_hash)
);
CREATE INDEX ix_user_memories_user ON user_memories (user_id) WHERE is_enabled;
CREATE INDEX ix_user_memories_emb  ON user_memories USING hnsw (embedding vector_cosine_ops);

-- ---- threads and the message tree -------------------------------------------
CREATE TABLE threads (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    persona_id      uuid REFERENCES personas(id) ON DELETE SET NULL,
    title           text NOT NULL DEFAULT 'New chat',
    title_is_auto   boolean NOT NULL DEFAULT true,
    model           text,
    is_pinned       boolean NOT NULL DEFAULT false,
    is_temporary    boolean NOT NULL DEFAULT false,
    active_leaf_id  uuid,
    settings        jsonb NOT NULL DEFAULT '{}'::jsonb,
    archived_at     timestamptz,
    deleted_at      timestamptz,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_threads_sidebar ON threads (user_id, is_pinned DESC, updated_at DESC)
    WHERE deleted_at IS NULL AND archived_at IS NULL;
CREATE INDEX ix_threads_title_trgm ON threads USING gin (title gin_trgm_ops);
CREATE INDEX ix_threads_temp_purge ON threads (created_at) WHERE is_temporary;

CREATE TABLE messages (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    thread_id         uuid NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
    parent_id         uuid,
    sibling_index     integer NOT NULL,
    role              message_role NOT NULL,
    status            message_status NOT NULL DEFAULT 'complete',
    content           text NOT NULL DEFAULT '',
    thinking_content  text,
    mcp_tool_calls    jsonb NOT NULL DEFAULT '[]'::jsonb,
    agent_steps       jsonb NOT NULL DEFAULT '[]'::jsonb,
    citations         jsonb NOT NULL DEFAULT '[]'::jsonb,
    artifacts         jsonb NOT NULL DEFAULT '[]'::jsonb,
    attachments       jsonb NOT NULL DEFAULT '[]'::jsonb,
    model             text,
    usage             jsonb,
    finish_reason     text,
    error             text,
    feedback          smallint CHECK (feedback IN (-1, 1)),
    feedback_comment  text,
    content_tsv       tsvector GENERATED ALWAYS AS (to_tsvector('simple', content)) STORED,
    created_at        timestamptz NOT NULL DEFAULT now(),
    updated_at        timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT uq_messages_id_thread UNIQUE (id, thread_id),
    CONSTRAINT fk_messages_parent FOREIGN KEY (parent_id, thread_id)
        REFERENCES messages (id, thread_id) ON DELETE CASCADE,
    CONSTRAINT uq_messages_sibling UNIQUE NULLS NOT DISTINCT (thread_id, parent_id, sibling_index),
    CONSTRAINT ck_not_self_parent CHECK (parent_id IS DISTINCT FROM id)
);
CREATE INDEX ix_messages_parent    ON messages (thread_id, parent_id);
CREATE INDEX ix_messages_thread_t  ON messages (thread_id, created_at);
CREATE INDEX ix_messages_fts       ON messages USING gin (content_tsv);
CREATE INDEX ix_messages_streaming ON messages (updated_at) WHERE status = 'streaming';

ALTER TABLE threads
    ADD CONSTRAINT fk_threads_active_leaf FOREIGN KEY (active_leaf_id)
    REFERENCES messages (id) ON DELETE SET NULL DEFERRABLE INITIALLY DEFERRED;

ALTER TABLE user_memories
    ADD CONSTRAINT fk_memories_thread  FOREIGN KEY (source_thread_id)  REFERENCES threads (id)  ON DELETE SET NULL,
    ADD CONSTRAINT fk_memories_message FOREIGN KEY (source_message_id) REFERENCES messages (id) ON DELETE SET NULL;
