# 01 — End-to-End System Architecture

> Scope: self-hosted ChatGPT/Claude/Gemini/Open WebUI-class platform.
> Stack: React 19 SPA · Python (`uv` workspace) · FastAPI · LangGraph multi-agent · FastMCP + `langchain-mcp-adapters` · Vertex AI (Gemini, Application Default Credentials) · PostgreSQL 16 + pgvector via psycopg 3 (plain SQL) · Redis (ARQ) · MinIO · SearXNG · Docling · Faster-Whisper · Kokoro/Piper · Docker/E2B sandbox · Nginx.
>
> Repo layout, `uv` workspace config and Dockerfiles: [doc 00](./00-monorepo-uv.md).

## 1.1 Component Topology

```mermaid
flowchart LR
    subgraph Client
        B[Browser<br/>React 19 SPA<br/>Zustand + TanStack Query]
    end

    subgraph Edge
        N[Nginx<br/>static SPA + /api proxy<br/>proxy_buffering off for SSE]
    end

    subgraph AppTier["App tier (stateless, N replicas)"]
        API[FastAPI async<br/>REST + SSE + JWT/RBAC]
        LG[LangGraph Multi-Agent Orchestrator<br/>supervisor + specialist sub-agents<br/>in-process, per-request run]
        MCPC[MCP Client Layer<br/>per-run MultiServerMCPClient<br/>+ server registry]
        LLM[Vertex AI client<br/>langchain-google-vertexai<br/>Application Default Credentials]
    end

    subgraph WorkerTier["Worker tier"]
        W[ARQ Worker<br/>ingestion, embeddings,<br/>memory extraction, title gen,<br/>usage rollups]
    end

    subgraph Data
        PG[(PostgreSQL 16<br/>pgvector + tsvector<br/>app tables + LangGraph checkpoints)]
        R[(Redis<br/>rate limit, ARQ queue,<br/>stream cancel pub/sub,<br/>SSE replay buffer)]
        M[(MinIO S3<br/>uploads, artifacts,<br/>audio, images)]
    end

    subgraph Inference
        VX[Vertex AI<br/>Gemini models<br/>no API key, service account via ADC]
        EMB[Vertex AI embeddings<br/>text-embedding-005, 768-d]
        STT[Faster-Whisper]
        TTS[Kokoro / Piper]
    end

    subgraph MCP["FastMCP servers (built-in, internal network only)"]
        MWS[web_search MCP<br/>web_search, read_url]
        MRAG[rag MCP<br/>rag_search, list_collections]
        MSB[sandbox MCP<br/>run_python]
    end

    EXTMCP[Third-party MCP servers<br/>registered by admin or user<br/>via the MCP registry]

    subgraph Tools
        S[SearXNG]
        PW[Playwright + BeautifulSoup]
        SB[Sandbox containers<br/>ephemeral Docker / E2B<br/>no network, cgroup limits]
        DL[Docling<br/>in worker]
    end

    B -->|HTTPS| N
    N -->|/ static| B
    N -->|/api/*| API
    API --> LG
    LG --> LLM
    LLM --> VX
    LG -->|MCP tool calls| MCPC
    MCPC -->|streamable HTTP + signed tool token| MWS
    MCPC -->|streamable HTTP + signed tool token| MRAG
    MCPC -->|streamable HTTP + signed tool token| MSB
    MCPC -->|per-server credentials only| EXTMCP
    MWS --> S
    MWS --> PW
    MRAG -->|read-only role| PG
    MSB --> SB
    LG -->|AsyncPostgresSaver| PG
    API --> PG
    API --> R
    API --> M
    API -->|enqueue| R
    R --> W
    W --> DL
    W --> EMB
    W --> PG
    W --> M
    W --> LLM
    API --> STT
    API --> TTS
    SB -->|artifacts: plots, files| M
```

### Service responsibilities

| Service | Responsibility | State | Scaling |
|---|---|---|---|
| **nginx** | Serve `dist/`, SPA fallback to `index.html`, reverse-proxy `/api`, TLS termination, SSE-safe config | none | horizontal |
| **api** | AuthN/Z, CRUD, SSE streaming, LangGraph invocation, presigned MinIO URLs, rate-limit enforcement | stateless (state in PG/Redis) | horizontal |
| **worker** | Docling parse → chunk → embed → upsert; memory extraction; title generation; usage aggregation | stateless | horizontal by queue |
| **postgres** | System of record, vectors, FTS, LangGraph checkpoints | stateful | primary + replica |
| **redis** | ARQ queue, rate-limit counters, cancel signals, short-lived SSE replay buffer | ephemeral | single / sentinel |
| **minio** | Binary objects | stateful | single / distributed |
| **searxng** | Metasearch, JSON output enabled, no public exposure | none | optional |
| **mcp-web-search** | FastMCP server: `web_search` (SearXNG), `read_url` (SSRF-guarded fetch, Playwright fallback). Verifies the signed tool token | none | horizontal |
| **mcp-rag** | FastMCP server: `rag_search`, `list_collections`. Hybrid RRF query over pgvector with a read-only DB role, scoped by the token's `cols` claim | none | horizontal |
| **mcp-sandbox** | FastMCP server: `run_python`. Spawns an ephemeral container (Docker or E2B backend), returns stdout, stderr and file refs | none | horizontal |
| **mcp-registry (inside api)** | Stores admin and user registered third-party MCP servers, discovers their tools, builds a per-run `MultiServerMCPClient` filtered by persona and user permissions | Postgres | with api |

### Required Nginx settings for SSE

```nginx
location /api/ {
    proxy_pass http://api:8000;
    proxy_http_version 1.1;
    proxy_set_header Connection "";
    proxy_set_header X-Request-ID $request_id;
    proxy_buffering off;            # critical: no buffering of event-stream
    proxy_cache off;
    proxy_read_timeout 3600s;       # long deep-research runs
    chunked_transfer_encoding on;
    add_header X-Accel-Buffering no;
}
location / {
    root /usr/share/nginx/html;
    try_files $uri /index.html;     # React Router v7 SPA fallback
}
```

## 1.2 Data Flows

### Flow A — Chat turn (streaming)

```mermaid
sequenceDiagram
    participant UI as React SPA
    participant NG as Nginx
    participant API as FastAPI
    participant R as Redis
    participant LG as LangGraph
    participant LLM as Vertex AI (Gemini)
    participant PG as PostgreSQL

    UI->>NG: POST /api/threads/{id}/messages/stream (JWT, parent_id, content, tools)
    NG->>API: proxy
    API->>PG: INSERT user message (parent_id) in tx; set thread.active_leaf_id
    API->>PG: INSERT assistant message placeholder (status=streaming)
    API-->>UI: SSE message_created {user_message_id, assistant_message_id}
    API->>LG: astream_events(v2, config={thread_id=<branch-key>})
    loop graph execution
        LG->>PG: load persona/memories/RAG as needed
        LG->>LLM: stream completion
        LLM-->>LG: token / reasoning deltas
        LG-->>API: events (on_chat_model_stream from the synthesizer, on_custom_event: agent_step, mcp_tool_*, citation)
        API-->>UI: SSE agent_step / thinking / token / mcp_tool_start / mcp_tool_end / citation / artifact
    end
    API->>PG: UPDATE assistant message (content, thinking, agent_steps, mcp_tool_calls, citations, artifacts, usage, status=complete)
    API->>R: enqueue memory_extract + title_generate (ARQ)
    API-->>UI: SSE done {usage, finish_reason}
    Note over UI,API: Stop → POST /messages/{id}/cancel (a bare disconnect only starts a 20 s grace timer) → status=aborted, partial content persisted (doc 03, 3.11)
```

### Flow B — Document ingestion (async)

1. `POST /api/collections/{id}/documents` (multipart) → API streams to MinIO (`raw/{doc_id}`), inserts `documents(status=queued)`, enqueues `ingest_document(doc_id)` → `202 Accepted`.
2. Worker: download from MinIO → **Docling** convert → structure-aware chunking (heading-path preserved, page numbers kept) → batch embed (Vertex AI `text-embedding-005`, 768-d) → bulk insert `document_chunks` (embedding + generated `tsvector`) → `documents.status=ready`.
3. Progress: worker writes `documents.progress` and `PUBLISH`es to `doc:{id}`; `GET /api/documents/{id}/events` (SSE) relays it, UI also polls via TanStack Query as fallback.
4. Failures: ARQ retry with exponential backoff (max 3); terminal failure sets `status=failed`, `error` text.

### Flow C — Hybrid retrieval

```
query ──► embed(query) ─► dense top-K (HNSW cosine, K=40, filter collection_ids/metadata)
   └────► websearch_to_tsquery ─► sparse top-K (GIN ts_rank_cd, K=40, same filters)
                     └── Reciprocal Rank Fusion: score = Σ 1/(60 + rank_i) ──► top-N (N=8)
                     └── optional cross-encoder rerank (bge-reranker) ──► citations [{n, chunk_id, doc, page}]
```

Both queries run in a single round trip via two CTEs and a `FULL OUTER JOIN` fusion (see doc 02, section 2.5).

### Flow D — Deep Research

User toggles **Deep Research** → the supervisor routes to the **Research Agent** subgraph: plan → fan-out sub-queries, each calling the `web_search` and `rag_search` MCP tools through the MCP tool node → `read_url` on top hits → reflect (gaps?) → loop (bounded) → the Synthesizer writes the cited report. Every node emits `agent_step` events, and every MCP call emits `mcp_tool_start` / `mcp_tool_end` (doc 03).

### Flow E — Code sandbox

The **Coding/Artifact Agent** calls the `run_python` MCP tool → the `mcp-sandbox` server (token scope `sandbox:run`) starts an ephemeral container (`--network none --read-only --memory 512m --cpus 1 --pids-limit 128 --cap-drop ALL --security-opt no-new-privileges`, optionally gVisor `runsc`) with a 30 s wall clock → returns `{stdout, stderr, files[]}` → files are uploaded to MinIO → the backend converts file refs into `artifact` events with presigned URLs. E2B is a drop-in alternative behind the same `SandboxBackend` interface.

### Flow G — MCP server registry and tool discovery

1. Admin (global) or user (personal) registers a server: `POST /api/mcp-servers { name, transport, url|command, auth }`. Credentials are Fernet-encrypted.
2. The backend connects once (`initialize`, then `tools/list`), validates and caches the tool list (`mcp_servers.tools_cache`), and marks the server `healthy` or `unreachable`.
3. At run start, `build_mcp_client(user, persona)` selects enabled servers: built-ins, plus global servers allowed by the persona, plus the user's own servers. It builds a **per-run** `MultiServerMCPClient` where built-in servers get the signed tool token and third-party servers get only their own stored credentials.
4. Tools are namespaced `server__tool`, filtered by the persona's allow-list and the model's `supports_tools`, then bound to the specialist agents. Tool schemas and results from third-party servers are treated as untrusted (doc 03).

### Flow F — Voice

- **STT:** `POST /api/voice/stt` (audio blob, `audio/webm;codecs=opus`) → Faster-Whisper (CTranslate2, int8) → `{text, language}`.
- **TTS:** `POST /api/voice/tts` `{message_id|text, voice}` → Kokoro/Piper → streamed `audio/mpeg` chunks (chunked by sentence so playback starts early). Results cached in MinIO keyed by `sha256(text+voice)`.

## 1.3 Deployment Topology (Docker Compose)

```yaml
services:
  nginx:      { image: "nginx:1.27-alpine", ports: ["80:80", "443:443"], depends_on: [api] }
  migrate:    { build: { context: ., dockerfile: docker/backend.Dockerfile }, command: "python -m app.db.migrate", depends_on: [postgres] }   # plain SQL from backend/sql
  api:        { build: { context: ., dockerfile: docker/backend.Dockerfile }, command: "uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000", depends_on: { migrate: { condition: service_completed_successfully }, redis: { condition: service_started }, minio: { condition: service_started } } }
  worker:     { build: { context: ., dockerfile: docker/worker.Dockerfile }, command: "arq app.worker.settings.WorkerSettings", depends_on: [migrate, redis, minio] }
  mcp-web-search: { build: { context: ., dockerfile: docker/mcp.Dockerfile }, networks: [backend, egress] }   # full definitions in doc 00, 0.5
  mcp-rag:        { build: { context: ., dockerfile: docker/mcp.Dockerfile }, networks: [backend] }          # read-only DB role
  mcp-sandbox:    { build: { context: ., dockerfile: docker/mcp.Dockerfile }, networks: [sandbox] }
  postgres:   { image: "pgvector/pgvector:pg16", volumes: ["pgdata:/var/lib/postgresql/data"] }
  redis:      { image: "redis:7-alpine", command: "redis-server --appendonly yes" }
  minio:      { image: "minio/minio", command: "server /data --console-address :9001", volumes: ["miniodata:/data"] }
  searxng:    { image: "searxng/searxng", volumes: ["./infra/searxng:/etc/searxng"] }  # enable json format
  # no model server: Gemini and embeddings run on Vertex AI, authenticated by the attached GCP service account (ADC)
  # the sandbox image (docker/sandbox.Dockerfile) is pulled by mcp-sandbox and run per call
  stt:        { image: "fedirz/faster-whisper-server" }
  tts:        { image: "ghcr.io/remsky/kokoro-fastapi-cpu" }
```

Network segmentation:

- `edge`: nginx and api.
- `backend`: api, worker, postgres, redis, minio, searxng, stt, tts. Internal network with no route out.
- `egress`: the only network with internet access. Joined by `api` and `worker` (Vertex AI), `mcp-rag` (query embeddings via Vertex AI), `mcp-web-search` (public web fetch) and `searxng` (upstream search engines).
- `sandbox`: api and `mcp-sandbox` only.

Only `nginx` publishes host ports. Sandbox containers spawned by the runner get `--network none`.

**Hardening note:** giving `mcp-sandbox` access to `docker.sock` is root-equivalent on the host. For production, run that server on a separate VM, use rootless Docker or gVisor, or use the E2B backend. It is reachable only from `api` and requires a valid tool token with the `sandbox:run` scope.

Build contexts, the `uv` workspace layout and the Dockerfiles are in [00 — Monorepo and uv workspace](./00-monorepo-uv.md).

## 1.4 Trust Boundaries and Cross-Cutting Concerns

| Concern | Decision |
|---|---|
| **AuthN** | Short-lived JWT access token (15 min, held in client memory) plus rotating refresh token (7 d, httpOnly `SameSite=Strict` cookie, stored hashed in DB, reuse detection revokes the whole token family). |
| **AuthZ** | RBAC (`admin`, `user`). Every query is scoped by `user_id`. Model visibility is enforced server-side when resolving the model alias, not only in the UI. |
| **Untrusted content** | Web pages, uploaded documents and tool output are untrusted input. They are wrapped in delimited blocks, never placed in the system role, and tool calls triggered right after untrusted content are logged. |
| **MCP trust** | Built-in servers get a signed, short-lived tool token (doc 00, 0.4). Third-party servers get only their own configured credentials, never the tool token. Tool descriptions and results from third-party servers are untrusted (they can carry prompt injection), tool names are namespaced, each server has call and time limits, and the persona allow-list decides which tools an agent can see. |
| **Rate limiting** | Redis token bucket per user and per IP, with a stricter bucket on `/auth/*` and on streaming endpoints (concurrent streams per user). |
| **Object storage** | MinIO objects are private. The client only receives short-lived presigned URLs minted after an ownership check. |
| **Secrets** | Vertex AI needs no key: Application Default Credentials come from the attached service account (`roles/aiplatform.user`), or from a mounted ADC file in local development only. Keys for optional OpenAI-compatible endpoints and MCP credentials are Fernet-encrypted and never returned to the client. |
| **Observability** | Structured JSON logs with `X-Request-ID`, OpenTelemetry traces across API, graph nodes and tools, and Prometheus metrics (TTFT, tokens/s, queue depth, ingestion latency). |
| **Backpressure** | A slow client cannot block graph execution. The per-run outbox merges consecutive `token` and `thinking` deltas, so memory grows with text produced, not event count, and no text is dropped (doc 03, 3.9). |

Next: [02 — Database Schema](./02-database-schema.md)
