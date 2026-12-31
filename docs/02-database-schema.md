# 02 — PostgreSQL 16 + pgvector Schema

Conventions:

- **IDs:** `uuid` primary keys. Generate UUIDv7 in the app (time-ordered, better B-tree locality than v4). `gen_random_uuid()` is the SQL fallback default.
- **Timestamps:** `timestamptz`, always UTC.
- **Extensions:** `vector`, `citext`, `pg_trgm`.
- **No ORM, no Alembic.** The app talks to Postgres through native `psycopg` 3 (async pool) with plain SQL. The schema is a set of numbered, forward-only SQL files in `backend/sql/` applied by `python -m app.db.migrate` (2.7, 2.8). The DDL in this document is the design reference, and the SQL files are the source of truth for what is deployed.
- **LangGraph checkpoint tables** (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations`) are created by `AsyncPostgresSaver.setup()`. They are **not** part of the SQL migrations. Run `setup()` once at startup behind an advisory lock.
- **Embedding dimension is fixed per column.** Vertex AI `text-embedding-005` is 768-d (`bge-m3` would be 1024-d). This blueprint uses **768 (text-embedding-005)**, requested with `output_dimensionality=768`. Each chunk stores `embedding_model`, so a model change means adding a new column or table and re-embedding. Never mix dimensions in one column.

## 2.1 Extensions and enums

```sql
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS citext;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TYPE user_role       AS ENUM ('admin', 'user');
CREATE TYPE message_role    AS ENUM ('system', 'user', 'assistant', 'tool');
CREATE TYPE message_status  AS ENUM ('streaming', 'complete', 'aborted', 'error');
CREATE TYPE document_status AS ENUM ('queued', 'processing', 'ready', 'failed');
CREATE TYPE visibility      AS ENUM ('private', 'shared', 'public');
```

## 2.2 Identity and auth

```sql
CREATE TABLE users (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email          citext NOT NULL UNIQUE,
    display_name   text NOT NULL,
    password_hash  text NOT NULL,
    role           user_role NOT NULL DEFAULT 'user',
    is_active      boolean NOT NULL DEFAULT true,
    avatar_url     text,
    settings       jsonb NOT NULL DEFAULT '{}'::jsonb,   -- theme, default_model, memory_enabled, etc.
    last_login_at  timestamptz,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now()
);

-- Rotating refresh tokens with reuse detection: all tokens in a family are revoked
-- if an already-rotated token is presented again.
CREATE TABLE refresh_tokens (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id      uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    family_id    uuid NOT NULL,
    token_hash   bytea NOT NULL UNIQUE,              -- sha256 of the opaque token
    expires_at   timestamptz NOT NULL,
    rotated_at   timestamptz,                        -- set when exchanged for a new token
    revoked_at   timestamptz,
    user_agent   text,
    ip           inet,
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_refresh_tokens_user   ON refresh_tokens (user_id);
CREATE INDEX ix_refresh_tokens_family ON refresh_tokens (family_id);
```

## 2.3 Personas and long-term memory

```sql
CREATE TABLE personas (
    id                     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id               uuid REFERENCES users(id) ON DELETE CASCADE,   -- NULL = system persona
    name                   text NOT NULL,
    description            text NOT NULL DEFAULT '',
    icon                   text,
    system_prompt          text NOT NULL DEFAULT '',
    default_model          text,                                           -- models.alias
    temperature            numeric(3,2) CHECK (temperature BETWEEN 0 AND 2),
    top_p                  numeric(3,2) CHECK (top_p BETWEEN 0 AND 1),
    max_tokens             integer CHECK (max_tokens > 0),
    enabled_tools          text[] NOT NULL DEFAULT '{}',                   -- web_search, code_sandbox, deep_research, artifacts
    conversation_starters  jsonb NOT NULL DEFAULT '[]'::jsonb,
    visibility             visibility NOT NULL DEFAULT 'private',
    created_at             timestamptz NOT NULL DEFAULT now(),
    updated_at             timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_personas_owner      ON personas (owner_id);
CREATE INDEX ix_personas_visibility ON personas (visibility) WHERE visibility <> 'private';
-- Pinned knowledge collections: see persona_collections in 2.5.

CREATE TABLE user_memories (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id            uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    content            text NOT NULL,                        -- "Prefers TypeScript over JavaScript"
    category           text NOT NULL DEFAULT 'general',      -- preference | fact | project | style
    content_hash       bytea NOT NULL,                       -- sha256(normalized content), dedupe
    embedding          vector(768),                          -- relevance-based recall at chat time
    is_enabled         boolean NOT NULL DEFAULT true,        -- user can disable without deleting
    source_thread_id   uuid,                                 -- FK added in 2.4 once threads exist
    source_message_id  uuid,                                 -- FK added in 2.4 once messages exist
    created_at         timestamptz NOT NULL DEFAULT now(),
    updated_at         timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, content_hash)
);
CREATE INDEX ix_user_memories_user ON user_memories (user_id) WHERE is_enabled;
CREATE INDEX ix_user_memories_emb  ON user_memories USING hnsw (embedding vector_cosine_ops);
```

## 2.4 Threads and the message tree

```sql
CREATE TABLE threads (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    persona_id      uuid REFERENCES personas(id) ON DELETE SET NULL,
    title           text NOT NULL DEFAULT 'New chat',
    title_is_auto   boolean NOT NULL DEFAULT true,           -- false once the user renames it
    model           text,                                    -- last-used model alias
    is_pinned       boolean NOT NULL DEFAULT false,
    is_temporary    boolean NOT NULL DEFAULT false,          -- incognito: no memory read/write, purged by TTL job
    active_leaf_id  uuid,                                    -- tip of the branch the user is viewing (FK below)
    settings        jsonb NOT NULL DEFAULT '{}'::jsonb,      -- per-thread tool toggles, temperature override
    archived_at     timestamptz,
    deleted_at      timestamptz,                             -- soft delete, hard-purged by worker
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()       -- bumped on every new message; drives sidebar order
);
-- Sidebar: pinned first, then recency; Today / Yesterday / Previous 7 Days grouping is done client-side
CREATE INDEX ix_threads_sidebar ON threads (user_id, is_pinned DESC, updated_at DESC)
    WHERE deleted_at IS NULL AND archived_at IS NULL;
CREATE INDEX ix_threads_title_trgm ON threads USING gin (title gin_trgm_ops);
CREATE INDEX ix_threads_temp_purge ON threads (created_at) WHERE is_temporary;

CREATE TABLE messages (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    thread_id         uuid NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
    parent_id         uuid,                                  -- NULL = root of the tree
    sibling_index     integer NOT NULL,                      -- 0-based position among siblings; drives "< 1/N >"
    role              message_role NOT NULL,
    status            message_status NOT NULL DEFAULT 'complete',
    content           text NOT NULL DEFAULT '',              -- final visible answer (markdown)
    thinking_content  text,                                  -- reasoning stream, rendered in the collapsible block
    mcp_tool_calls    jsonb NOT NULL DEFAULT '[]'::jsonb,    -- [{id,server,tool,args,status,summary,duration_ms,agent}] rendered as "server -> tool" traces
    agent_steps       jsonb NOT NULL DEFAULT '[]'::jsonb,    -- [{id,agent,kind,label,status,detail}] supervisor routing and sub-agent progress
    citations         jsonb NOT NULL DEFAULT '[]'::jsonb,    -- [{n,kind:"web"|"rag",title,url,doc_id,chunk_id,page,snippet}]
    artifacts         jsonb NOT NULL DEFAULT '[]'::jsonb,    -- [{id,type,title,language,version,content|object_key}]
    attachments       jsonb NOT NULL DEFAULT '[]'::jsonb,    -- [{object_key,mime,name,size,kind:"image"|"pdf"|"audio"|"code"}]
    model             text,                                  -- model that produced this message (differs per sibling)
    usage             jsonb,                                 -- {prompt_tokens,completion_tokens,reasoning_tokens,ttft_ms}
    finish_reason     text,                                  -- stop | length | tool_calls | aborted | error
    error             text,
    feedback          smallint CHECK (feedback IN (-1, 1)),  -- thumbs down / up
    feedback_comment  text,
    content_tsv       tsvector GENERATED ALWAYS AS (to_tsvector('simple', content)) STORED,
    created_at        timestamptz NOT NULL DEFAULT now(),
    updated_at        timestamptz NOT NULL DEFAULT now(),

    -- Target for the composite FK below; guarantees a parent lives in the SAME thread.
    CONSTRAINT uq_messages_id_thread UNIQUE (id, thread_id),
    CONSTRAINT fk_messages_parent FOREIGN KEY (parent_id, thread_id)
        REFERENCES messages (id, thread_id) ON DELETE CASCADE,        -- deleting a node deletes its subtree
    -- Stable sibling numbering. NULLS NOT DISTINCT (PG15+) also covers multiple roots (edited first prompt).
    CONSTRAINT uq_messages_sibling UNIQUE NULLS NOT DISTINCT (thread_id, parent_id, sibling_index),
    CONSTRAINT ck_not_self_parent CHECK (parent_id IS DISTINCT FROM id)
);
CREATE INDEX ix_messages_parent   ON messages (thread_id, parent_id);
CREATE INDEX ix_messages_thread_t ON messages (thread_id, created_at);
CREATE INDEX ix_messages_fts      ON messages USING gin (content_tsv);
CREATE INDEX ix_messages_streaming ON messages (updated_at) WHERE status = 'streaming';  -- reaper for orphans

-- Deferred because threads and messages reference each other.
ALTER TABLE threads
    ADD CONSTRAINT fk_threads_active_leaf FOREIGN KEY (active_leaf_id)
    REFERENCES messages (id) ON DELETE SET NULL DEFERRABLE INITIALLY DEFERRED;

ALTER TABLE user_memories
    ADD CONSTRAINT fk_memories_thread  FOREIGN KEY (source_thread_id)  REFERENCES threads (id)  ON DELETE SET NULL,
    ADD CONSTRAINT fk_memories_message FOREIGN KEY (source_message_id) REFERENCES messages (id) ON DELETE SET NULL;
```

### Tree rules

| Action | Tree operation |
|---|---|
| Send a message | Insert user node with `parent_id = active_leaf_id`, then an assistant child. Set `active_leaf_id` to the assistant node. |
| Edit a user prompt | Insert a **new sibling** of the edited node (same `parent_id`, `sibling_index = max + 1`), then generate a fresh assistant child. The old subtree is untouched. |
| Regenerate | Insert a new assistant **sibling** under the same user parent. |
| Switch `< 1/N >` | Client picks sibling `k` and walks down via each node's last-selected child. The server persists only `active_leaf_id`. |
| Delete a branch | `DELETE` the node. The composite FK cascades to the subtree, and `active_leaf_id` falls back to the parent. |

**Allocating `sibling_index` safely:** inside the insert transaction, take `SELECT ... FROM messages WHERE id = :parent FOR UPDATE` (or `SELECT ... FROM threads WHERE id = :thread FOR UPDATE` for roots), then `COALESCE(MAX(sibling_index), -1) + 1`. The unique constraint is the backstop. On `unique_violation`, retry once.

**Cycle safety:** `parent_id` must reference an existing row and new rows are only ever inserted as leaves, so cycles cannot form. No trigger is needed unless re-parenting is ever added.

### Loading the active path (root to leaf, one query)

```sql
WITH RECURSIVE path AS (
    SELECT m.*, 0 AS depth FROM messages m WHERE m.id = :active_leaf_id AND m.thread_id = :thread_id
    UNION ALL
    SELECT p.*, path.depth + 1
    FROM messages p JOIN path ON p.id = path.parent_id AND p.thread_id = path.thread_id
)
SELECT path.*,
       (SELECT count(*) FROM messages s
         WHERE s.thread_id = path.thread_id AND s.parent_id IS NOT DISTINCT FROM path.parent_id) AS sibling_count
FROM path ORDER BY depth DESC;
```

The `GET /threads/{id}` endpoint instead returns the **whole tree** (flat rows, no `content_tsv`), and the client resolves paths locally (doc 04). Use the query above server-side when building LLM context.

## 2.5 Knowledge: collections, documents, chunks

```sql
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

-- Persona <-> collection pinning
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
    object_key     text NOT NULL,                       -- MinIO key: raw/{doc_id}
    content_sha256 bytea NOT NULL,                      -- dedupe within a collection
    status         document_status NOT NULL DEFAULT 'queued',
    progress       smallint NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
    error          text,
    page_count     integer,
    chunk_count    integer NOT NULL DEFAULT 0,
    metadata       jsonb NOT NULL DEFAULT '{}'::jsonb,  -- user tags, source url, author, lang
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
    collection_id    uuid NOT NULL REFERENCES collections(id) ON DELETE CASCADE,  -- denormalized for filtered search
    chunk_index      integer NOT NULL,
    content          text NOT NULL,
    token_count      integer NOT NULL,
    page_start       integer,                            -- exact page citation
    page_end         integer,
    heading_path     text[] NOT NULL DEFAULT '{}',       -- {"3 Methods","3.2 Training"}
    metadata         jsonb NOT NULL DEFAULT '{}'::jsonb, -- chunk-level: element type (table|text|code), bbox
    embedding        vector(768) NOT NULL,
    embedding_model  text NOT NULL,                      -- e.g. 'text-embedding-005'
    content_tsv      tsvector GENERATED ALWAYS AS (to_tsvector('english', content)) STORED,
    created_at       timestamptz NOT NULL DEFAULT now(),
    UNIQUE (document_id, chunk_index)
);
-- Dense: HNSW, cosine. m/ef_construction trade build time and RAM for recall.
CREATE INDEX ix_chunks_embedding ON document_chunks
    USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64);
-- Sparse: full-text
CREATE INDEX ix_chunks_tsv        ON document_chunks USING gin (content_tsv);
CREATE INDEX ix_chunks_collection ON document_chunks (collection_id);
CREATE INDEX ix_chunks_metadata   ON document_chunks USING gin (metadata jsonb_path_ops);
```

Notes:

- **Ranking caveat:** PostgreSQL `ts_rank_cd` is not true BM25 (no global IDF, no length normalization tuning). It is adequate when fused with RRF, since only the rank order matters. For real BM25, swap in ParadeDB `pg_search` or `VectorChange/pg_bm25` behind the same query shape.
- **Filtered HNSW pitfall:** with a `WHERE collection_id = ANY(...)` filter, the index scan can return fewer than K rows. On pgvector 0.8+ set `SET LOCAL hnsw.iterative_scan = relaxed_order; SET LOCAL hnsw.ef_search = 100;` per query. On older versions, over-fetch with `LIMIT 200` and filter in an outer query.
- **Bulk load:** insert chunks in batches of 100 to 500 inside one transaction per document. Do not drop and recreate the HNSW index per upload. `maintenance_work_mem` of 1 GB or more helps for initial builds.
- **Per-user visibility:** a user may search collections where `owner_id = :uid OR visibility IN ('shared','public')`. Resolve the allowed `collection_id[]` first, then pass it into the search.

### Hybrid search (dense + sparse + Reciprocal Rank Fusion), one round trip

```sql
-- params: :qvec vector(768), :qtext text, :collection_ids uuid[], :k int = 40, :n int = 8, :rrf_k int = 60
WITH dense AS (
    SELECT id, row_number() OVER (ORDER BY embedding <=> :qvec) AS rnk
    FROM document_chunks
    WHERE collection_id = ANY(:collection_ids)
    ORDER BY embedding <=> :qvec
    LIMIT :k
),
sparse AS (
    SELECT id, row_number() OVER (ORDER BY ts_rank_cd(content_tsv, q) DESC) AS rnk
    FROM document_chunks, websearch_to_tsquery('english', :qtext) q
    WHERE collection_id = ANY(:collection_ids) AND content_tsv @@ q
    ORDER BY ts_rank_cd(content_tsv, q) DESC
    LIMIT :k
),
fused AS (
    SELECT COALESCE(d.id, s.id) AS id,
           COALESCE(1.0 / (:rrf_k + d.rnk), 0) + COALESCE(1.0 / (:rrf_k + s.rnk), 0) AS score,
           d.rnk AS dense_rank, s.rnk AS sparse_rank
    FROM dense d FULL OUTER JOIN sparse s ON s.id = d.id
)
SELECT c.id AS chunk_id, c.document_id, doc.filename, c.content, c.page_start, c.page_end,
       c.heading_path, f.score, f.dense_rank, f.sparse_rank
FROM fused f
JOIN document_chunks c ON c.id = f.id
JOIN documents doc     ON doc.id = c.document_id
ORDER BY f.score DESC
LIMIT :n;
```

Metadata filters (`doc.metadata @> :filter::jsonb`) go into the `WHERE` of both CTEs through a join on `documents`, or are pushed down by denormalizing hot keys into `document_chunks.metadata`.

## 2.5b MCP server registry

Built-in FastMCP servers (`web_search`, `rag`, `sandbox`) are seeded as `scope='builtin'` rows by a migration, so built-in and third-party servers share one code path. Admins create `global` servers. Users create `user` servers visible only to themselves.

```sql
CREATE TYPE mcp_transport AS ENUM ('streamable_http', 'sse', 'stdio');
CREATE TYPE mcp_scope     AS ENUM ('builtin', 'global', 'user');

CREATE TABLE mcp_servers (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    scope              mcp_scope NOT NULL,
    owner_id           uuid REFERENCES users(id) ON DELETE CASCADE,       -- NULL for builtin and global
    name               text NOT NULL CHECK (name ~ '^[a-z][a-z0-9_]{1,31}$'),   -- namespace prefix: name__tool
    display_name       text NOT NULL,
    description        text NOT NULL DEFAULT '',
    transport          mcp_transport NOT NULL,
    url                text,                                              -- http transports
    command            text,                                              -- stdio only
    args               jsonb NOT NULL DEFAULT '[]'::jsonb,                -- stdio args
    env_enc            bytea,                                             -- Fernet: env vars for stdio
    auth_type          text NOT NULL DEFAULT 'none' CHECK (auth_type IN ('none', 'bearer', 'header', 'tool_token')),
    auth_enc           bytea,                                             -- Fernet: token or header map. Never serialized to clients
    is_enabled         boolean NOT NULL DEFAULT true,
    status             text NOT NULL DEFAULT 'unknown' CHECK (status IN ('unknown', 'healthy', 'unreachable', 'auth_failed')),
    last_checked_at    timestamptz,
    last_error         text,
    tools_cache        jsonb NOT NULL DEFAULT '[]'::jsonb,                -- [{name, description, input_schema}] from tools/list
    tools_cache_at     timestamptz,
    call_timeout_s     integer NOT NULL DEFAULT 30 CHECK (call_timeout_s BETWEEN 1 AND 300),
    max_calls_per_run  integer NOT NULL DEFAULT 20 CHECK (max_calls_per_run BETWEEN 1 AND 200),
    requires_approval  boolean NOT NULL DEFAULT false,                    -- every call pauses for user approval (interrupt)
    created_at         timestamptz NOT NULL DEFAULT now(),
    updated_at         timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT ck_mcp_owner_scope CHECK ((scope = 'user') = (owner_id IS NOT NULL)),
    -- stdio launches a local process: never allowed for user-registered servers (arbitrary command execution)
    CONSTRAINT ck_mcp_stdio_scope CHECK (transport <> 'stdio' OR scope <> 'user'),
    CONSTRAINT ck_mcp_transport_fields CHECK (
        (transport = 'stdio' AND command IS NOT NULL) OR (transport <> 'stdio' AND url IS NOT NULL)),
    -- tool_token auth means "send the signed per-run token": only valid for builtin servers
    CONSTRAINT ck_mcp_tool_token_scope CHECK (auth_type <> 'tool_token' OR scope = 'builtin'),
    CONSTRAINT uq_mcp_name UNIQUE NULLS NOT DISTINCT (scope, owner_id, name)
);
CREATE INDEX ix_mcp_servers_owner ON mcp_servers (owner_id) WHERE owner_id IS NOT NULL;

-- Which servers (and optionally which tools) a persona may use. No row = not available to that persona.
CREATE TABLE persona_mcp_servers (
    persona_id     uuid NOT NULL REFERENCES personas(id) ON DELETE CASCADE,
    mcp_server_id  uuid NOT NULL REFERENCES mcp_servers(id) ON DELETE CASCADE,
    allowed_tools  text[],                                                -- NULL = all tools of that server
    PRIMARY KEY (persona_id, mcp_server_id)
);
CREATE INDEX ix_persona_mcp_server ON persona_mcp_servers (mcp_server_id);

-- Per-user on/off switch for global servers (users cannot edit them, only opt out).
CREATE TABLE user_mcp_preferences (
    user_id        uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    mcp_server_id  uuid NOT NULL REFERENCES mcp_servers(id) ON DELETE CASCADE,
    is_enabled     boolean NOT NULL,
    PRIMARY KEY (user_id, mcp_server_id)
);

-- Audit and metering of every MCP call. Arguments are stored redacted. Results are never stored here.
CREATE TABLE mcp_call_log (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id        uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    message_id     uuid REFERENCES messages(id) ON DELETE SET NULL,
    mcp_server_id  uuid REFERENCES mcp_servers(id) ON DELETE SET NULL,
    server_name    text NOT NULL,
    tool_name      text NOT NULL,
    status         text NOT NULL,                        -- ok | error | timeout | denied
    duration_ms    integer,
    args_redacted  jsonb,
    created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_mcp_call_user_time ON mcp_call_log (user_id, created_at DESC);
```

Tool resolution for a run: `builtin` servers allowed by the persona, plus `global` servers allowed by the persona and not opted out by the user, plus the user's own `user` servers allowed by the persona. A persona with no `persona_mcp_servers` rows gets no MCP tools. The persona allow-list (`allowed_tools`) is applied on top of the namespaced name `server__tool`.

## 2.6 Admin, model registry and usage analytics

```sql
-- Provider endpoints configured by admins. The default is Vertex AI, which needs no key: it authenticates with
-- Application Default Credentials (the attached GCP service account). Keys exist only for optional
-- openai_compatible endpoints and are encrypted at the app layer.
CREATE TABLE llm_endpoints (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name            text NOT NULL UNIQUE,
    provider        text NOT NULL,                 -- vertex_ai | openai_compatible
    base_url        text,                          -- NULL for vertex_ai
    config          jsonb NOT NULL DEFAULT '{}'::jsonb,   -- {"project": "...", "location": "us-central1"}
    api_key_enc     bytea,                         -- Fernet ciphertext; never serialized to clients
    is_enabled      boolean NOT NULL DEFAULT true,
    created_at      timestamptz NOT NULL DEFAULT now()
);

-- Models exposed in the header switcher. Capability flags drive the Vision / Reasoning / Tools badges.
CREATE TABLE models (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    alias              text NOT NULL UNIQUE,        -- what the client sends as `model`
    endpoint_id        uuid NOT NULL REFERENCES llm_endpoints(id) ON DELETE CASCADE,
    upstream_name      text NOT NULL,               -- e.g. "gemini-2.5-flash"
    display_name       text NOT NULL,
    supports_vision    boolean NOT NULL DEFAULT false,
    supports_reasoning boolean NOT NULL DEFAULT false,
    supports_tools     boolean NOT NULL DEFAULT false,
    context_window     integer,
    reasoning_format   text,                        -- think_tags | reasoning_content | none (how to extract thinking)
    is_enabled         boolean NOT NULL DEFAULT true,
    visibility         text NOT NULL DEFAULT 'all' CHECK (visibility IN ('all', 'admin', 'restricted')),
    sort_order         integer NOT NULL DEFAULT 0
);

-- Used when visibility = 'restricted'
CREATE TABLE model_permissions (
    model_id  uuid NOT NULL REFERENCES models(id) ON DELETE CASCADE,
    user_id   uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (model_id, user_id)
);

CREATE TABLE app_settings (
    key         text PRIMARY KEY,                   -- e.g. 'signup_enabled', 'default_model', 'searxng_url'
    value       jsonb NOT NULL,
    is_secret   boolean NOT NULL DEFAULT false,
    updated_by  uuid REFERENCES users(id) ON DELETE SET NULL,
    updated_at  timestamptz NOT NULL DEFAULT now()
);

-- One row per LLM call (chat, title, memory extraction, embeddings). Range-partition by month once volume grows.
CREATE TABLE usage_events (
    id                 bigint GENERATED ALWAYS AS IDENTITY,
    user_id            uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    thread_id          uuid REFERENCES threads(id) ON DELETE SET NULL,
    message_id         uuid REFERENCES messages(id) ON DELETE SET NULL,
    model_alias        text NOT NULL,
    kind               text NOT NULL,               -- chat | title | memory | embedding | stt | tts
    prompt_tokens      integer NOT NULL DEFAULT 0,
    completion_tokens  integer NOT NULL DEFAULT 0,
    reasoning_tokens   integer NOT NULL DEFAULT 0,
    latency_ms         integer,
    ttft_ms            integer,
    status             text NOT NULL DEFAULT 'ok',  -- ok | error | aborted
    created_at         timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (id, created_at)
) PARTITION BY RANGE (created_at);
CREATE INDEX ix_usage_user_time  ON usage_events (user_id, created_at DESC);
CREATE INDEX ix_usage_model_time ON usage_events (model_alias, created_at DESC);

CREATE TABLE audit_log (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    actor_id    uuid REFERENCES users(id) ON DELETE SET NULL,
    action      text NOT NULL,                      -- user.role_change, model.update, settings.update
    target      text,
    detail      jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at  timestamptz NOT NULL DEFAULT now()
);
```

Two caveats on `usage_events`. Partitioned tables require the partition key in every unique constraint, hence `PRIMARY KEY (id, created_at)`. Foreign keys *from* a partitioned table to other tables are supported, but nothing can reference `usage_events` itself. Create monthly partitions with a worker cron job or `pg_partman`.

## 2.7 Data access with psycopg 3 (no ORM)

All queries are plain SQL with bound parameters. Rows come back as dicts (`dict_row`), and the API layer maps them to Pydantic models. `jsonb` parameters are wrapped in `psycopg.types.json.Jsonb`, and vectors in `pgvector.Vector`.

```python
# backend/app/db/pool.py
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from pgvector.psycopg import register_vector_async


async def _configure(conn) -> None:
    await register_vector_async(conn)          # needs the `vector` extension, so run after migrations


def make_pool(dsn: str, max_size: int = 10) -> AsyncConnectionPool:
    # open=False: the FastAPI lifespan calls `await pool.open()`. Use one pool per process and
    # `async with pool.connection() as conn` per request or per run task. Never share a connection across tasks.
    return AsyncConnectionPool(dsn, min_size=1, max_size=max_size, open=False,
                               configure=_configure, kwargs={"row_factory": dict_row})
```

The LangGraph checkpointer needs its own pool with `autocommit=True` and `prepare_threshold=0` (doc 03, 3.10). Count both pools, the worker pools and the `mcp-rag` pool against Postgres `max_connections`.

```python
# backend/app/db/repo/messages.py: sibling allocation inside the caller's transaction
import psycopg
from psycopg.types.json import Jsonb


async def add_child(conn: psycopg.AsyncConnection, *, thread_id, parent_id, role: str,
                    content: str = "", model: str | None = None, attachments: list | None = None) -> dict:
    for attempt in (0, 1):                                   # one retry on a sibling_index race
        try:
            async with conn.transaction():                   # becomes a SAVEPOINT when already in a transaction
                # Serialise writers per thread: simple and sufficient.
                await conn.execute("SELECT 1 FROM threads WHERE id = %s FOR UPDATE", (thread_id,))
                cur = await conn.execute(
                    """SELECT COALESCE(MAX(sibling_index), -1) + 1 AS idx
                         FROM messages
                        WHERE thread_id = %s AND parent_id IS NOT DISTINCT FROM %s""",
                    (thread_id, parent_id))
                idx = (await cur.fetchone())["idx"]
                cur = await conn.execute(
                    """INSERT INTO messages (thread_id, parent_id, sibling_index, role, content, model, attachments)
                       VALUES (%s, %s, %s, %s::message_role, %s, %s, %s)
                       RETURNING *""",
                    (thread_id, parent_id, idx, role, content, model, Jsonb(attachments or [])))
                return await cur.fetchone()
        except psycopg.errors.UniqueViolation:
            if attempt == 1:
                raise
    raise RuntimeError("unreachable")
```

```python
# backend/app/db/repo/messages.py: active path, root to leaf (the recursive CTE from 2.4)
ACTIVE_PATH_SQL = """
WITH RECURSIVE path AS (
    SELECT m.*, 0 AS depth FROM messages m WHERE m.id = %(leaf)s AND m.thread_id = %(thread)s
    UNION ALL
    SELECT p.*, path.depth + 1
      FROM messages p JOIN path ON p.id = path.parent_id AND p.thread_id = path.thread_id
)
SELECT * FROM path ORDER BY depth DESC
"""

async def load_active_path(conn, thread_id, leaf_id) -> list[dict]:
    cur = await conn.execute(ACTIVE_PATH_SQL, {"leaf": leaf_id, "thread": thread_id})
    return await cur.fetchall()
```

```python
# mcp_servers/rag/src/rag_mcp/search.py: the hybrid query from 2.5 with named parameters
from pgvector import Vector

async def hybrid_search(pool, qvec: list[float], qtext: str, collection_ids: list, *, k=40, n=8, rrf_k=60):
    async with pool.connection() as conn:
        async with conn.transaction():
            await conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")   # pgvector 0.8+
            await conn.execute("SET LOCAL hnsw.ef_search = 100")
            cur = await conn.execute(HYBRID_SQL, {"qvec": Vector(qvec), "qtext": qtext,
                                                  "cols": collection_ids, "k": k, "n": n, "rrf_k": rrf_k})
            return await cur.fetchall()
```

`HYBRID_SQL` is the statement in 2.5 with `:qvec` written as `%(qvec)s::vector`, `:collection_ids` as `%(cols)s`, and the other parameters as `%(name)s`.

Conventions for the repo layer:

- One module per aggregate under `backend/app/db/repo/` (`threads.py`, `messages.py`, `users.py`, `memories.py`, `mcp.py`, `knowledge.py`). Functions take a connection as the first argument and never open their own, so the caller controls the transaction.
- Every statement is parameterised. Never format values into SQL strings. Dynamic `ORDER BY` or column lists come from an allow-list and are composed with `psycopg.sql.SQL` and `sql.Identifier`.
- `uuid`, `timestamptz`, `jsonb`, `text[]`, `bytea` and `vector` round-trip natively. Pass `Jsonb(...)` for `jsonb` and `Vector(...)` for vectors.
- The partitioned `usage_events` table needs no special handling for inserts. The `DEFAULT` partition accepts rows until monthly partitions exist.

## 2.8 Migrations and operations notes

1. **Plain SQL, forward only.** `backend/sql/NNNN_name.sql`, applied in order by `python -m app.db.migrate` (`backend/app/db/migrate.py`). Each file runs in its own transaction and is recorded in `schema_migrations` with a SHA-256 checksum. The runner refuses to continue if an applied file was edited, so schema changes are always a new numbered file.
2. **Concurrency.** The runner takes `pg_advisory_lock(727002)`, so replicas or restarts cannot apply a file twice. In Compose it runs as a one-shot `migrate` service, and `api` and `worker` wait for `service_completed_successfully`.
3. **What the files contain today.** `0001_core.sql` (extensions, enums, identity, personas, memories, threads, messages), `0002_knowledge_mcp_admin.sql` (knowledge base, MCP registry with the three seeded built-in servers, Vertex AI endpoint and Gemini models, usage with a `DEFAULT` partition, audit), `0003_rag_readonly_grants.sql` (`SELECT`-only grants for the `moa_rag_ro` role). The role itself is created on first start by `infra/postgres/init/01-roles.sh`, because init scripts run before the tables exist.
4. **Statements that cannot run in a transaction** (`CREATE INDEX CONCURRENTLY`, `ALTER TYPE ... ADD VALUE` on older Postgres) need their own runner mode. Until one exists, apply them by hand, or add a `-- no-transaction` marker that the runner honours.
5. **Create the HNSW index after the first bulk import** if you seed data. The build is much faster on a populated table. For live tables use `CREATE INDEX CONCURRENTLY`.
6. **LangGraph checkpointer setup.** `AsyncPostgresSaver.setup()` runs once at startup behind `pg_advisory_lock(727001)` (doc 03, 3.10). Its tables are not in `backend/sql/`.
7. **Checkpoint retention.** Checkpoints grow per graph step. A worker cron deletes checkpoint rows for threads that are deleted, temporary, or idle for more than N days.
8. **Soft-delete purge.** The worker hard-deletes `threads` where `deleted_at < now() - interval '30 days'`. Cascades remove messages. MinIO objects referenced in `attachments` and `artifacts` are removed by the same job.
9. **Orphaned streams.** If the API process dies mid-stream, `messages.status` stays `streaming`. A reaper marks rows older than 5 minutes (via `ix_messages_streaming`) as `error` with `error='interrupted'`.
10. **Monthly partitions.** A worker cron creates next month's `usage_events` partition ahead of time. Until then rows land in `usage_events_default`.

Next: [03 — Backend: LangGraph and SSE](./03-backend-langgraph-sse.md)
