-- 0002_knowledge_mcp_admin: knowledge base, MCP registry, model registry, usage. Source: docs/02-database-schema.md
-- Embeddings are 768-d (Vertex AI text-embedding-005). Changing model/dimension = new column + re-embed.

-- ---- knowledge --------------------------------------------------------------
CREATE TABLE collections (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id     uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name         text NOT NULL,
    description  text NOT NULL DEFAULT '',
    visibility   visibility NOT NULL DEFAULT 'private',
    settings     jsonb NOT NULL DEFAULT '{"chunk_size":800,"chunk_overlap":100}'::jsonb,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (owner_id, name)
);

CREATE TABLE persona_collections (
    persona_id    uuid NOT NULL REFERENCES personas(id) ON DELETE CASCADE,
    collection_id uuid NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    PRIMARY KEY (persona_id, collection_id)
);
CREATE INDEX ix_persona_collections_coll ON persona_collections (collection_id);

CREATE TABLE documents (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    collection_id  uuid NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    owner_id       uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    filename       text NOT NULL,
    mime_type      text NOT NULL,
    size_bytes     bigint NOT NULL,
    object_key     text NOT NULL,
    content_sha256 bytea NOT NULL,
    status         document_status NOT NULL DEFAULT 'queued',
    progress       smallint NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
    error          text,
    page_count     integer,
    chunk_count    integer NOT NULL DEFAULT 0,
    metadata       jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (collection_id, content_sha256)
);
CREATE INDEX ix_documents_collection ON documents (collection_id, created_at DESC);
CREATE INDEX ix_documents_status     ON documents (status) WHERE status IN ('queued', 'processing');
CREATE INDEX ix_documents_metadata   ON documents USING gin (metadata jsonb_path_ops);

CREATE TABLE document_chunks (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id      uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    collection_id    uuid NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    chunk_index      integer NOT NULL,
    content          text NOT NULL,
    token_count      integer NOT NULL,
    page_start       integer,
    page_end         integer,
    heading_path     text[] NOT NULL DEFAULT '{}',
    metadata         jsonb NOT NULL DEFAULT '{}'::jsonb,
    embedding        vector(768) NOT NULL,
    embedding_model  text NOT NULL,
    content_tsv      tsvector GENERATED ALWAYS AS (to_tsvector('english', content)) STORED,
    created_at       timestamptz NOT NULL DEFAULT now(),
    UNIQUE (document_id, chunk_index)
);
CREATE INDEX ix_chunks_embedding  ON document_chunks USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64);
CREATE INDEX ix_chunks_tsv        ON document_chunks USING gin (content_tsv);
CREATE INDEX ix_chunks_collection ON document_chunks (collection_id);
CREATE INDEX ix_chunks_metadata   ON document_chunks USING gin (metadata jsonb_path_ops);

-- ---- MCP registry -----------------------------------------------------------
CREATE TYPE mcp_transport AS ENUM ('streamable_http', 'sse', 'stdio');
CREATE TYPE mcp_scope     AS ENUM ('builtin', 'global', 'user');

CREATE TABLE mcp_servers (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    scope              mcp_scope NOT NULL,
    owner_id           uuid REFERENCES users(id) ON DELETE CASCADE,
    name               text NOT NULL CHECK (name ~ '^[a-z][a-z0-9_]{1,31}$'),
    display_name       text NOT NULL,
    description        text NOT NULL DEFAULT '',
    transport          mcp_transport NOT NULL,
    url                text,
    command            text,
    args               jsonb NOT NULL DEFAULT '[]'::jsonb,
    env_enc            bytea,
    auth_type          text NOT NULL DEFAULT 'none' CHECK (auth_type IN ('none', 'bearer', 'header', 'tool_token')),
    auth_enc           bytea,
    is_enabled         boolean NOT NULL DEFAULT true,
    status             text NOT NULL DEFAULT 'unknown' CHECK (status IN ('unknown', 'healthy', 'unreachable', 'auth_failed')),
    last_checked_at    timestamptz,
    last_error         text,
    tools_cache        jsonb NOT NULL DEFAULT '[]'::jsonb,
    tools_cache_at     timestamptz,
    call_timeout_s     integer NOT NULL DEFAULT 30 CHECK (call_timeout_s BETWEEN 1 AND 300),
    max_calls_per_run  integer NOT NULL DEFAULT 20 CHECK (max_calls_per_run BETWEEN 1 AND 200),
    requires_approval  boolean NOT NULL DEFAULT false,
    created_at         timestamptz NOT NULL DEFAULT now(),
    updated_at         timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT ck_mcp_owner_scope CHECK ((scope = 'user') = (owner_id IS NOT NULL)),
    CONSTRAINT ck_mcp_stdio_scope CHECK (transport <> 'stdio' OR scope <> 'user'),
    CONSTRAINT ck_mcp_transport_fields CHECK (
        (transport = 'stdio' AND command IS NOT NULL) OR (transport <> 'stdio' AND url IS NOT NULL)),
    CONSTRAINT ck_mcp_tool_token_scope CHECK (auth_type <> 'tool_token' OR scope = 'builtin'),
    CONSTRAINT uq_mcp_name UNIQUE NULLS NOT DISTINCT (scope, owner_id, name)
);
CREATE INDEX ix_mcp_servers_owner ON mcp_servers (owner_id) WHERE owner_id IS NOT NULL;

CREATE TABLE persona_mcp_servers (
    persona_id     uuid NOT NULL REFERENCES personas(id) ON DELETE CASCADE,
    mcp_server_id  uuid NOT NULL REFERENCES mcp_servers(id) ON DELETE CASCADE,
    allowed_tools  text[],
    PRIMARY KEY (persona_id, mcp_server_id)
);
CREATE INDEX ix_persona_mcp_server ON persona_mcp_servers (mcp_server_id);

CREATE TABLE user_mcp_preferences (
    user_id        uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    mcp_server_id  uuid NOT NULL REFERENCES mcp_servers(id) ON DELETE CASCADE,
    is_enabled     boolean NOT NULL,
    PRIMARY KEY (user_id, mcp_server_id)
);

CREATE TABLE mcp_call_log (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id        uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    message_id     uuid REFERENCES messages(id) ON DELETE SET NULL,
    mcp_server_id  uuid REFERENCES mcp_servers(id) ON DELETE SET NULL,
    server_name    text NOT NULL,
    tool_name      text NOT NULL,
    status         text NOT NULL,
    duration_ms    integer,
    args_redacted  jsonb,
    created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_mcp_call_user_time ON mcp_call_log (user_id, created_at DESC);

-- Built-in servers. rag and sandbox stay disabled until their roadmap phase (docs/06).
INSERT INTO mcp_servers (scope, name, display_name, description, transport, url, auth_type, is_enabled) VALUES
  ('builtin', 'web_search', 'Web Search', 'SearXNG search and page reader', 'streamable_http', 'http://mcp-web-search:8100/mcp', 'tool_token', true),
  ('builtin', 'rag',        'Knowledge',  'Hybrid search over your documents', 'streamable_http', 'http://mcp-rag:8100/mcp',        'tool_token', false),
  ('builtin', 'sandbox',    'Python Sandbox', 'Run Python in an isolated container', 'streamable_http', 'http://mcp-sandbox:8100/mcp', 'tool_token', false);

-- ---- model registry (Vertex AI) and usage -----------------------------------
-- No API keys: Vertex AI authenticates with Application Default Credentials (the GCP service account).
CREATE TABLE llm_endpoints (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name            text NOT NULL UNIQUE,
    provider        text NOT NULL,                 -- vertex_ai | openai_compatible
    base_url        text,                          -- NULL for vertex_ai
    config          jsonb NOT NULL DEFAULT '{}'::jsonb,   -- {"project": "...", "location": "us-central1"}
    api_key_enc     bytea,                         -- only for openai_compatible endpoints; Fernet ciphertext, never serialized
    is_enabled      boolean NOT NULL DEFAULT true,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE models (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    alias              text NOT NULL UNIQUE,
    endpoint_id        uuid NOT NULL REFERENCES llm_endpoints(id) ON DELETE CASCADE,
    upstream_name      text NOT NULL,              -- e.g. gemini-2.5-flash
    display_name       text NOT NULL,
    supports_vision    boolean NOT NULL DEFAULT false,
    supports_reasoning boolean NOT NULL DEFAULT false,
    supports_tools     boolean NOT NULL DEFAULT false,
    context_window     integer,
    reasoning_format   text,                       -- think_tags | reasoning_content | none
    is_enabled         boolean NOT NULL DEFAULT true,
    visibility         text NOT NULL DEFAULT 'all' CHECK (visibility IN ('all', 'admin', 'restricted')),
    sort_order         integer NOT NULL DEFAULT 0
);

CREATE TABLE model_permissions (
    model_id  uuid NOT NULL REFERENCES models(id) ON DELETE CASCADE,
    user_id   uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (model_id, user_id)
);

-- Seed: one Vertex AI endpoint (project/location come from env and ADC) and two Gemini models.
INSERT INTO llm_endpoints (name, provider, config) VALUES ('vertex', 'vertex_ai', '{}'::jsonb);
INSERT INTO models (alias, endpoint_id, upstream_name, display_name, supports_vision, supports_reasoning, supports_tools, context_window, reasoning_format, sort_order)
SELECT 'gemini-flash', id, 'gemini-2.5-flash', 'Gemini 2.5 Flash', true, true, true, 1048576, 'reasoning_content', 1 FROM llm_endpoints WHERE name = 'vertex';
INSERT INTO models (alias, endpoint_id, upstream_name, display_name, supports_vision, supports_reasoning, supports_tools, context_window, reasoning_format, sort_order)
SELECT 'gemini-pro', id, 'gemini-2.5-pro', 'Gemini 2.5 Pro', true, true, true, 1048576, 'reasoning_content', 2 FROM llm_endpoints WHERE name = 'vertex';

CREATE TABLE app_settings (
    key         text PRIMARY KEY,
    value       jsonb NOT NULL,
    is_secret   boolean NOT NULL DEFAULT false,
    updated_by  uuid REFERENCES users(id) ON DELETE SET NULL,
    updated_at  timestamptz NOT NULL DEFAULT now()
);

-- One row per LLM call. Partitioned by month; the DEFAULT partition guarantees inserts never fail
-- before the worker cron (or pg_partman) creates the monthly partitions.
CREATE TABLE usage_events (
    id                 bigint GENERATED ALWAYS AS IDENTITY,
    user_id            uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    thread_id          uuid REFERENCES threads(id) ON DELETE SET NULL,
    message_id         uuid REFERENCES messages(id) ON DELETE SET NULL,
    model_alias        text NOT NULL,
    kind               text NOT NULL,              -- chat | title | memory | embedding | stt | tts
    prompt_tokens      integer NOT NULL DEFAULT 0,
    completion_tokens  integer NOT NULL DEFAULT 0,
    reasoning_tokens   integer NOT NULL DEFAULT 0,
    latency_ms         integer,
    ttft_ms            integer,
    status             text NOT NULL DEFAULT 'ok',
    created_at         timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (id, created_at)
) PARTITION BY RANGE (created_at);
CREATE TABLE usage_events_default PARTITION OF usage_events DEFAULT;
CREATE INDEX ix_usage_user_time  ON usage_events (user_id, created_at DESC);
CREATE INDEX ix_usage_model_time ON usage_events (model_alias, created_at DESC);

CREATE TABLE audit_log (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    actor_id    uuid REFERENCES users(id) ON DELETE SET NULL,
    action      text NOT NULL,
    target      text,
    detail      jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at  timestamptz NOT NULL DEFAULT now()
);
