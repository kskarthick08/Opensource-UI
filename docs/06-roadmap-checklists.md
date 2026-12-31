# 06 — Phased Execution Roadmap and Production Checklists

Each phase ships something usable, ends with an exit gate that must pass before the next phase starts, and lists the pitfalls that usually cost the most time.

| Phase | Theme | Outcome |
|---|---|---|
| 1 | `uv` monorepo, React shell, FastAPI SSE, message tree | Single-user chat with branching, streaming and Stop, on the final repo layout |
| 2 | Auth, personas, long-term memory | Multi-user, RBAC, personas, model registry, memory |
| 3 | FastMCP tool servers and dynamic MCP registry | Supervisor graph, `web_search` MCP server, user and admin registered servers, tool traces in the UI |
| 4 | Hybrid RAG and Deep Research agent | Knowledge collections, `rag` MCP server, cited answers, Deep Research subgraph |
| 5 | Split-screen artifacts, Python sandbox, voice | Artifact drawer, `sandbox` MCP server, STT and TTS |

Build-order decisions that follow from the MCP architecture:

- The **supervisor graph exists from Phase 1**, with no specialists. With no tools available it routes straight to the synthesizer (doc 03, 3.5), so later phases only add nodes and servers.
- Each built-in MCP server ships with the feature it serves: `web_search` in Phase 3, `rag` in Phase 4, `sandbox` in Phase 5. The registry, per-run client and tool node (Phase 3) are generic and are tested against a throwaway **fixture MCP server** in `mcp_servers/` tests, so Phase 3 does not depend on RAG or the sandbox.
- The `mcp_servers` rows for `rag` and `sandbox` are seeded `is_enabled = false` until their phase.

## Phase 1 — `uv` monorepo, React shell, FastAPI SSE, message tree

**Scope**

- Repository per doc 00: root `pyproject.toml` (virtual workspace), `backend/` member, `mcp_servers/_common` member (empty but locked), `frontend/` (Vite, React 19, TypeScript), `docker/` and `infra/`. `uv.lock` committed, `uv lock --check` in CI.
- Ruff and Pytest configured (doc 00, 0.2), async tests with `asyncio_mode = "auto"`, a CI job running `uv sync --frozen`, ruff, mypy, pytest, `tsc --noEmit` and `vitest`.
- Docker: `backend.Dockerfile` (multi-stage, `uv sync --frozen --no-dev --package moa-backend`), `frontend.Dockerfile`, Nginx with the SSE settings from doc 01, Compose with `postgres`, `migrate`, `api` and `nginx`. No model server: the LLM is Vertex AI.
- Backend: plain SQL schema for `threads` and `messages` in `backend/sql/` applied by `python -m app.db.migrate` (doc 02, 2.4 and 2.8), `add_child()` over psycopg (doc 02, 2.7), the streaming endpoint, cancel, reattach (in-memory replay buffer is fine now), thread and message CRUD.
- Vertex AI (Gemini) through Application Default Credentials (doc 03, 3.13), with `backend/scripts/vertex_smoke.py` run against a real GCP project before building on it. The LangGraph supervisor graph from doc 03 with only `prepare`, `supervisor`, `synthesizer` and `finalize`, and `AsyncPostgresSaver` set up in the lifespan.
- Frontend: app shell with collapsible sidebar (new chat, search, date grouping), header model switcher, centered chat canvas, composer, `chatStore`, `streamStore`, `uiStore`, SSE client with rAF buffering, Stop, edit, regenerate and `< 1/N >`, markdown with Shiki and KaTeX, collapsible thinking block.
- Stub the pieces that come later, so the UI layout is final: composer pills (disabled), right drawer (empty), MCP Servers page (empty state), persona switcher (single system persona).

**Pitfalls and solutions**

| Pitfall | Solution |
|---|---|
| `uv sync` in a workspace installs only one member, or a Docker build breaks on a missing member manifest | `--all-packages` locally, `--package <name>` in images, and copy **every** member `pyproject.toml` before `uv sync --frozen` (doc 00, 0.6) |
| `uv.lock` drifts and `--frozen` silently builds old versions | `uv lock --check` in CI, never run `uv sync` without `--frozen` in images |
| Nginx buffers the stream, so tokens arrive in bursts | `proxy_buffering off`, `X-Accel-Buffering: no`, and test through Nginx, not only `uvicorn` |
| A user message is duplicated after a tab switch or network blip | `openWhenHidden: true` and an `onerror` that throws (doc 04, 4.5), plus `Idempotency-Key` |
| Two quick sends create the same `sibling_index` | Lock the thread row inside `add_child()` and keep the unique constraint as backstop |
| Stop leaves the DB showing `streaming` forever | Persist from the accumulator in a shielded `finally` (doc 03, 3.10) and run the orphan reaper |
| Reasoning text leaks into the answer, or the answer vanishes | Stateful think-tag splitter, the `STREAM_NODES` filter and an early reasoning contract test (doc 03, 3.9) |
| `adispatch_custom_event` events never reach the client | Pass `config` explicitly to `emit()` and cover the bridge with an integration test that asserts `agent_step` arrives |
| Token-per-render makes long answers sluggish | rAF buffer and block-memoized markdown from day one. Retrofitting is painful |
| A psycopg connection shared across tasks | Take a connection from the pool per request or per run task (`async with pool.connection()`). Never store a connection on the run context |
| Blocking code in async endpoints | No sync DB drivers or `requests` in the event loop. Use `httpx.AsyncClient` |

**Exit gate:** `uv sync --frozen` builds both images from a clean checkout; streaming works through Nginx; edit and regenerate create siblings; reload restores the same branch from `active_leaf_id`; Stop persists a partial answer as `aborted`; killing the API mid-stream leaves no row stuck in `streaming` after the reaper runs; a `agent_step` event for the supervisor route is visible in the UI timeline.

## Phase 2 — Auth, personas, long-term memory

**Scope**

- Add `users`, `refresh_tokens`, `personas`, `user_memories`, `llm_endpoints`, `models`, `model_permissions`, `app_settings`, `usage_events`, `audit_log` (doc 02).
- Auth: Argon2id, access JWT (15 min, in memory), rotating refresh cookie with reuse detection, `require_admin`, per-user scoping on every query.
- Redis added: rate limiting, replay buffer moved from memory to Redis, `run:cancel` pub/sub. ARQ worker (`worker.Dockerfile`) with `generate_title` and `memory_extract`.
- Personas CRUD and picker. System prompt, sampling parameters and enabled modes feed the `prepare` node. The `persona_mcp_servers` table exists but is empty until Phase 3.
- Memories: async extraction from user turns, recall in `prepare`, a Settings page to view, edit, disable and delete, per-user opt-out, incognito skip.
- Admin: LLM endpoint and model registry (replacing env-configured models), model visibility, usage dashboard, audit log.
- Frontend: login and register, route guards in React Router v7, a refresh interceptor, Settings and Admin routes (lazy loaded), personas directory, memories manager.

**Pitfalls and solutions**

| Pitfall | Solution |
|---|---|
| Refresh cookie not sent, or sent on every request | `Path=/api/auth`, `HttpOnly`, `SameSite=Strict`, `Secure`. Same origin through Nginx means no CORS credential setup |
| Concurrent refreshes from several tabs trigger reuse detection and log everyone out | One in-flight refresh promise plus `navigator.locks` or `BroadcastChannel`, and a 10 s grace window for the just-rotated token |
| IDOR: fetching another user's thread by id | A single `get_owned_thread(user, id)` helper everywhere, plus a test that iterates all routes with a second user |
| Model visibility only enforced in the UI | Re-check in the stream endpoint and in persona save (doc 05, 5.7) |
| Memory pollution (one-off facts, secrets, wrong facts) | Strict extractor prompt, cap of 3 per turn, hash dedupe, visible "Undo" toast, bulk delete. Never extract in temporary chats |
| A web page makes the system "remember" something | Extract from user turns only. Tool-derived content never enters the extractor input (doc 03, 3.12) |
| Provider API keys leaked | Fernet-encrypt at rest, never serialize, redact in logs |
| `models` drifts from what Vertex AI serves (model names get retired or renamed) | A health check that sends a minimal request per enabled alias and flags the ones that fail |
| Vertex AI calls fail with auth errors | On GCP use the attached service account with `roles/aiplatform.user`. Locally run `gcloud auth application-default login` and mount the ADC file through `docker-compose.dev.yml`. Never bake a key file into an image |

**Exit gate:** two users cannot see each other's data (automated test over all routes); an admin registers a Vertex AI model alias and exposes it to one user only; memories appear after a conversation, can be edited and are used in the next chat; temporary chat writes none.

## Phase 3 — FastMCP tool servers and dynamic MCP registry

**Scope**

- `mcp_servers/web_search` (SearXNG, `read_url` with the SSRF guard, Playwright fallback) as a FastMCP server with the `Envelope` result shape and tool-token auth (doc 03, 3.2). `mcp.Dockerfile`, Compose services on the internal network, `searxng` added. `_common` gets `auth.py` and `envelope.py`.
- Registry tables (`mcp_servers`, `persona_mcp_servers`, `user_mcp_preferences`, `mcp_call_log`) and the seed migration for the built-in rows. REST endpoints from doc 05, 5.7b, and the persona `PUT /personas/{id}/mcp-servers` link.
- Backend: per-run `MultiServerMCPClient` with namespacing and guards (doc 03, 3.3), the MCP tool node with citation numbering (3.6), the research specialist, and the supervisor router with its fallbacks (3.5). `emit()` events `agent_step`, `mcp_tool_start`, `mcp_tool_end` and `citation` flow through the bridge.
- Interrupt and resume for `requires_approval` servers.
- Frontend: `mcpStore`, MCP Tools composer pill and popover, live tool badges, expandable traces, the agent timeline, citation pills and the Sources tab, the MCP Servers manager page and persona MCP allow-list editor.
- A fixture FastMCP server in tests (echo, slow, failing and injection-bearing tools) for integration tests of the client layer.

**Pitfalls and solutions**

| Pitfall | Solution |
|---|---|
| `langchain-mcp-adapters` or `fastmcp` API changes between releases | Pin both in `uv.lock`, and keep a contract test that boots a real FastMCP server and calls it through `MultiServerMCPClient` (doc 03, 3.3) |
| Tool token expires during a long run, or a shared client reuses a stale one | Build one client per run with a token TTL longer than the run cap, or inject headers through an auth hook (doc 03, 3.3) |
| A third-party server shadows a built-in tool name | Namespace every tool as `server__tool`, reserve built-in names at registration, and validate `name` with the DB check constraint |
| Prompt injection through tool descriptions or results | Cap and wrap descriptions, wrap every result in `<tool_result untrusted>`, never give the model the tool token, and require approval for side-effecting servers (`requires_approval`, interrupt) |
| SSRF through user-registered server URLs | Same guard as `read_url`: resolve DNS first, block private and link-local ranges, re-check each connection, with an admin allow-list for internal hosts |
| A user registers a `stdio` server and gets code execution | Forbidden for `scope = user` by a DB constraint and by the API. Only admins may create `stdio` servers |
| One slow or dead server stalls every run | Connect with an 8 s discovery timeout per server, skip failed servers, mark them `unreachable`, and degrade to plain chat when none are available |
| Runaway tool loops and costs | Per-server call budget per run, per-call timeout, `MAX_HANDOFFS`, per-specialist round cap and `recursion_limit` |
| Citation numbers differ between parallel calls | One run-scoped citation registry assigns `[n]`. Server results use `[S#]`, rewritten before the model sees them |
| Models without tool calling | Gate on `supports_tools`: `available_agents` is empty and the run is plain chat. The UI disables the pill with an explanation |
| Router structured output fails (any model) | Structured-output failure falls back to the synthesizer, and deterministic shortcuts handle common cases first |

**Exit gate:** a web question runs supervisor, research agent, `web_search` and `read_url`, and the UI shows the timeline, the `server -> tool` chips and working `[n]` pills; an admin and a user can each register an external MCP server, discover its tools and allow it for a persona; a server returning an injection payload does not change agent behavior in the test suite; killing one MCP server mid-run yields an error chip and a completed answer.

## Phase 4 — Hybrid RAG and the Deep Research agent

**Scope**

- Add `collections`, `persona_collections`, `documents`, `document_chunks` (HNSW and GIN indexes) and MinIO to Compose.
- ARQ job `ingest_document` in the worker image (`--group ingest`): MinIO download, Docling parse, structure-aware chunking with heading path and pages, batch embedding with Vertex AI `text-embedding-005` (768-d, asserted at insert), bulk insert, progress through Redis, retries. Docling model weights are baked into the image. Embeddings need no local weights.
- `mcp_servers/rag` FastMCP server with the hybrid RRF query (doc 02, 2.5), a read-only DB role, and access scoped by the tool token's `cols` claim. Enable its registry row.
- The `rag` specialist, `collection_ids` plumbing from persona pins and the composer, and per-thread ephemeral collections for chat attachments.
- The Deep Research subgraph (doc 03, 3.7): plan, parallel gather via `Send`, read, reflect, budgets and the live checklist UI.
- Frontend: Knowledge Base manager (collections, drag and drop upload, per-document progress through `/events`, chunk inspector), RAG citations with page numbers and exact passages in the Sources tab, the Deep Research pill.

**Pitfalls and solutions**

| Pitfall | Solution |
|---|---|
| Docling is heavy and blocks the event loop | Run it only in the worker, in a process pool, with a per-document timeout and worker concurrency of 1 or 2. Keep it out of the API image through the `ingest` dependency group |
| Embedding dimension mismatch after changing models | The dimension is fixed per column. Store `embedding_model`, keep one model per deployment, and treat a change as a reindex migration |
| Filtered HNSW queries return fewer than K rows | pgvector 0.8 `hnsw.iterative_scan = relaxed_order` and a higher `ef_search`, or over-fetch and filter. Test with a small collection inside a large table |
| `ts_rank_cd` is not BM25 | Acceptable under RRF. Keep the query shape stable so `pg_search` can replace it, and choose the FTS language per collection |
| Chunks split tables and code | Treat Docling tables and code blocks as atomic elements, prepend the heading path to the embedded text, and cite the raw text |
| The RAG MCP server leaks another user's documents | The token's `cols` claim is the only source of truth, the DB role is read-only, and a two-user test covers it |
| Large uploads exhaust memory or time out | Stream multipart straight to MinIO, enforce limits at Nginx and FastAPI, and dedupe by `content_sha256` |
| Retrieved text carries prompt injection | Wrap as untrusted, never place in the system role, and never let retrieved content trigger side-effect tools without approval |
| Deep Research is slow and looks hung | Stream `agent_step` events, keep `: ping` heartbeats, show elapsed time, allow Stop at any step |
| Deep Research loops or overspends | Hard caps on rounds, queries, pages, wall clock and tokens, enforced in code (doc 03, 3.7) |
| Planner or reflector output is invalid | Structured output with a fallback: the user question as a single sub-query, and "no gaps" on reflect failure |
| Hallucinated citations | Only the registry creates `[n]`, and a post-processor strips unregistered markers before persistence |

**Exit gate:** a 200-page PDF ingests in the background with live progress; a question is answered with page-accurate citations that open the exact chunk; a second user cannot retrieve it; Deep Research completes within its budget, survives a client reconnect, and streams a cited report; recall at 8 on a small golden set is recorded as a baseline.

## Phase 5 — Split-screen artifacts, Python sandbox, voice

**Scope**

- **Right drawer:** resizable split view with Artifact, Sources and Code output tabs. `artifactStore`, version history, code and preview toggle, user edits saved as versions, download, and "Ask the model to fix" on runtime errors (doc 04, 4.6).
- **Artifact renderers:** sandboxed iframe for HTML, React (compiled in a worker with an import allowlist), SVG and Mermaid. Artifact creation by the coding agent, the `artifact` event and the `/artifacts` endpoints (doc 05, 5.11).
- **`mcp_servers/sandbox`:** FastMCP server exposing `run_python` with a `SandboxBackend` interface (Docker first, E2B as an alternative), plots and files uploaded to MinIO and turned into `artifact` events by the tool node. Enable its registry row and the coding specialist. `docker/sandbox.Dockerfile` with pandas, numpy and matplotlib preinstalled.
- **Voice:** Faster-Whisper STT service with a mic button (`MediaRecorder`), Kokoro or Piper TTS service with a Read Aloud button and sentence-chunked playback.
- **Vision:** image attachments passed as `image_url` parts to models with `supports_vision`, with re-encoding and EXIF stripping on upload.
- Polish: feedback, share links, export, keyboard shortcuts, mobile layout.

**Pitfalls and solutions**

| Pitfall | Solution |
|---|---|
| Artifact code reads tokens or calls the API as the user | `<iframe sandbox="allow-scripts">` without `allow-same-origin`, CSP `default-src 'none'`, `postMessage` with source checks only. Never render artifacts at the app origin |
| Partial HTML or React renders broken while streaming | Show the code view while streaming and switch to preview on completion. Debounce preview rebuilds |
| Docker socket access gives the sandbox server root on the host | Run `mcp-sandbox` on a separate host or VM, use rootless Docker or gVisor, or use E2B. Reachable only from `api` and only with a token carrying `sandbox:run` (doc 01, 1.3) |
| Runaway or malicious code | `--network none`, read-only root, `--cap-drop ALL`, `no-new-privileges`, memory, CPU and pids limits, 30 s wall clock, tmpfs workdir, output caps, container removed in `finally` |
| A cancelled run leaves a container running | The server's wall-clock limit kills it regardless of whether it observes the disconnect (doc 03, 3.11) |
| Slow first execution | Keep a small warm pool of pre-pulled images and disable package installs at run time |
| Plot files cannot be shown | Collect files from a dedicated output directory, upload to MinIO, return presigned URLs, and cap count and size |
| Browser mic permission and format differences | Feature-detect `MediaRecorder` and `audio/webm;codecs=opus`, fall back to `audio/mp4` on Safari. HTTPS is required for the mic |
| STT hallucinates on silence | Enable VAD filtering and ignore empty or very short segments |
| TTS reads markdown, code and `[1]` markers aloud | Strip them server-side and cache by hash (doc 05, 5.10) |
| Vision models receive huge images | Downscale to about 2048 px on the longest edge and reject unsupported formats |

**Exit gate:** the model creates an HTML artifact that renders live in the drawer and survives edits; a plot request returns an image through the `sandbox` MCP server while an infinite loop and a network call are both contained; dictation and Read Aloud work end to end; the artifact iframe cannot read `localStorage` or call `/api` (automated test).

## Production readiness checklists

### Security

- [ ] TLS terminated at Nginx, HSTS on, HTTP redirects to HTTPS.
- [ ] Security headers: CSP for the SPA, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `frame-ancestors 'none'`.
- [ ] Secrets in env or a secret store only. `.env` is never committed. Provider keys, MCP credentials and `TOOL_TOKEN_SECRET` are rotated through a documented runbook.
- [ ] Argon2id, login lockout, refresh rotation with reuse detection, and logout-all tested.
- [ ] Every query scoped by `user_id`, with a cross-user test suite over all routes.
- [ ] MCP trust model verified: the tool token reaches only built-in servers, third-party servers receive only their own credentials, and the `rag` server's DB role is read-only.
- [ ] MCP registry hardening tested: SSRF on registered URLs, `stdio` restricted to admins, tool-name shadowing rejected, descriptions capped.
- [ ] Prompt-injection suite: injection payloads in tool results, tool descriptions and retrieved documents do not change agent behavior or trigger side-effect tools without approval.
- [ ] SSRF guard on `read_url` tested (private ranges, redirects, DNS rebinding, odd schemes).
- [ ] `mcp-sandbox` isolated on its own network or host, with limits verified by tests.
- [ ] Upload validation by magic bytes, size limits, image re-encoding.
- [ ] Rate limits on auth, streaming, uploads and MCP `test` calls. Concurrent streams per user capped.
- [ ] Dependency and image scanning in CI (`uv export --frozen | pip-audit`, `npm audit`, Trivy).

### Reliability and data

- [ ] Postgres backups with a tested restore, including pgvector data.
- [ ] MinIO versioning or replication, and lifecycle rules for temporary uploads.
- [ ] The SQL migration runner (`python -m app.db.migrate`) runs as a one-shot job before the API starts, and refuses edited migrations. Checkpointer `setup()` runs once behind an advisory lock.
- [ ] Orphan-stream reaper, soft-delete purge, checkpoint retention and upload cleanup scheduled in the worker.
- [ ] Connection budget calculated: the application psycopg pool, the checkpointer pool, worker pools and the `mcp-rag` pool stay under `max_connections`.
- [ ] Graceful shutdown persists active runs as aborted. Compose `stop_grace_period` matches.
- [ ] `/healthz` and `/readyz` for api, worker and every MCP server (`/healthz` custom route). Restart policies set.
- [ ] A dead MCP server degrades a run (error chip, answer still completes) and is marked `unreachable` in the registry, covered by a test.
- [ ] Sticky routing on `message_id`, or the documented reattach fallback accepted (doc 03, 3.10).

### Performance and capacity

- [ ] Load test of N concurrent streams (k6 or Locust): time to first token, tokens per second, event-loop lag, and MCP call latency.
- [ ] Uvicorn workers sized against Vertex AI per-project quotas (requests and tokens per minute), with client-side rate limiting and retry with backoff on `ResourceExhausted`.
- [ ] Per-run MCP client construction measured. If it dominates latency, cache tool discovery per server (doc 03, 3.3).
- [ ] HNSW parameters tuned on real data, `ef_search` set per query, `VACUUM` and `ANALYZE` scheduled.
- [ ] Frontend budget: initial JS under about 300 KB gzip, lazy chunks for Shiki, KaTeX, Mermaid and the editor.
- [ ] No unbounded in-memory structures: replay buffers capped, run registry cleaned, run counters cleared, outbox coalescing verified.

### Observability

- [ ] Structured JSON logs with request id, user id, thread id and message id, and no message content or secrets.
- [ ] Metrics: time to first token, tokens per second, stream duration, abort rate, MCP call latency and error rate per server, router fallback rate, queue depth, ingestion duration, DB pool usage.
- [ ] Traces across API, graph nodes, Vertex AI calls and MCP calls (OpenTelemetry, with the run id propagated to MCP servers as a header).
- [ ] Alerts: error rate, stuck `streaming` rows, queue backlog, MCP servers unreachable, disk usage, certificate expiry.
- [ ] Usage dashboards in the admin UI read from `usage_events` and `mcp_call_log`.

### Quality and delivery

- [ ] Unit tests: tree reducers, think splitter, outbox coalescing, RRF query, SSRF guard, citation registry and marker remapping.
- [ ] Integration tests (pytest, async, testcontainers): stream endpoint through Nginx, cancel, reattach, interrupt and resume, ingestion, the MCP client against a fixture FastMCP server.
- [ ] E2E (Playwright): send, stop, edit, regenerate, branch navigation and reload, MCP tool traces, upload and cited answer, artifact render.
- [ ] Contract tests: reasoning extraction per model family, tool calling per enabled model, `langchain-mcp-adapters` against a real FastMCP server.
- [ ] A retrieval golden set with recall tracking, and a prompt regression set for router, planner, memory and title prompts.
- [ ] CI: `uv lock --check`, ruff, mypy, tests, image builds with `uv sync --frozen`, vulnerability scan. A staging Compose environment mirrors production.
- [ ] Runbook covers model onboarding, registering an MCP server, embedding-model change and reindex, restore from backup, and key rotation.
