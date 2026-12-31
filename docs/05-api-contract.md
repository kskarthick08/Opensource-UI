# 05 — REST and SSE API Contract

Base path: `/api` (Nginx proxies to FastAPI). All bodies are JSON unless noted. All IDs are UUID strings. Timestamps are RFC 3339 UTC.

## 5.1 Conventions

| Topic | Rule |
|---|---|
| Auth | `Authorization: Bearer <access_token>`. Refresh token lives in an httpOnly cookie scoped to `/api/auth` |
| Errors | `{ "error": { "code": "string", "message": "string", "details": {...}? } }` with the matching HTTP status |
| Pagination | Cursor based: `?limit=50&cursor=<opaque>`. Response: `{ "items": [...], "next_cursor": "..."|null }` |
| Idempotency | `POST` endpoints that create messages accept `Idempotency-Key` (client UUID, stored 24 h in Redis). A repeat returns the original `message_created` data instead of creating a duplicate |
| Rate limits | `429` with `Retry-After`. Buckets: auth 10/min/IP, chat stream 30/min/user, uploads 20/min/user |
| Versioning | SSE payloads carry `v`. REST changes are additive within `/api`. Breaking changes move to `/api/v2` |
| Request id | Server returns `X-Request-ID` on every response and logs it |

Common error codes: `unauthorized` (401), `forbidden` (403), `not_found` (404), `validation_error` (422), `conflict` (409), `rate_limited` (429), `model_not_allowed` (403), `payload_too_large` (413).

## 5.2 Auth

| Method and path | Request | Response |
|---|---|---|
| `POST /auth/register` | `{ email, password, display_name }` | `201 { user }`. Disabled when `signup_enabled=false`. The first user becomes admin |
| `POST /auth/login` | `{ email, password }` | `200 { access_token, expires_in: 900, user }` and sets the refresh cookie |
| `POST /auth/refresh` | none (cookie) | `200 { access_token, expires_in }`. Rotates the refresh cookie. Reuse of a rotated token revokes the whole family and returns `401` |
| `POST /auth/logout` | none | `204`. Revokes the current refresh token |
| `POST /auth/logout-all` | none | `204`. Revokes every token family for the user |
| `GET /auth/me` | none | `200 { user }` |
| `PATCH /auth/me` | `{ display_name?, avatar_url?, settings? }` | `200 { user }` |
| `POST /auth/change-password` | `{ current_password, new_password }` | `204`. Revokes all other sessions |

```json
// user
{ "id": "…", "email": "a@b.co", "display_name": "Ada", "role": "user",
  "settings": { "theme": "dark", "memory_enabled": true, "default_model": "qwen3-32b" } }
```

Notes: passwords are hashed with Argon2id. Login failures return the same `401 invalid_credentials` whether the email exists or not, with a constant-time check. Five failures per account in 15 minutes triggers a short lockout.

## 5.3 Models

| Method and path | Response |
|---|---|
| `GET /models` | `{ items: [{ alias, display_name, supports_vision, supports_reasoning, supports_tools, context_window }] }`. Filtered by the caller's permissions, so hidden models never appear |

## 5.4 Threads

| Method and path | Request | Response |
|---|---|---|
| `GET /threads?limit&cursor&q&pinned&archived` | `q` does a trigram match on the title, plus full text over message content | `{ items: [ThreadSummary], next_cursor }` ordered by `is_pinned DESC, updated_at DESC` |
| `POST /threads` | `{ persona_id?, model?, is_temporary?, title? }` | `201 Thread`. The first message may also create the thread implicitly (see 5.5) |
| `GET /threads/{id}` | none | `200 { thread: Thread, messages: [Message] }`. **All** messages in the tree (flat), plus `active_leaf_id` |
| `PATCH /threads/{id}` | `{ title?, is_pinned?, archived?, active_leaf_id?, persona_id?, model?, settings? }` | `200 Thread`. `active_leaf_id` must belong to the thread. Setting `title` sets `title_is_auto=false` |
| `DELETE /threads/{id}` | none | `204`. Soft delete, purged by the worker after 30 days |
| `POST /threads/{id}/restore` | none | `200 Thread` |
| `GET /threads/search?q=` | none | `{ items: [{ thread_id, message_id, snippet, rank }] }` using the `content_tsv` index |
| `POST /threads/{id}/share` | `{ expires_in_days? }` | `201 { url }`. Read-only snapshot of the **active path** |

```json
// ThreadSummary
{ "id": "…", "title": "Refactor auth", "is_pinned": false, "is_temporary": false,
  "persona_id": null, "model": "qwen3-32b", "updated_at": "2026-12-29T08:30:00Z" }

// Thread = ThreadSummary + { "active_leaf_id": "…"|null, "settings": {}, "created_at": "…" }
```

## 5.5 Messages

```json
// Message (as returned by GET /threads/{id})
{
  "id": "…", "thread_id": "…", "parent_id": "…"|null, "sibling_index": 0,
  "role": "assistant", "status": "complete",
  "content": "markdown…", "thinking_content": "…"|null,
  "mcp_tool_calls": [{ "id": "…", "server": "web_search", "tool": "web_search", "agent": "research",
                       "args": {"query": "…"}, "status": "ok", "summary": "6 results", "duration_ms": 840 }],
  "agent_steps":    [{ "id": "route-0", "agent": "supervisor", "kind": "route", "label": "Routing to research",
                       "status": "done", "detail": "needs current information" }],
  "citations":   [{ "n": 1, "kind": "web", "title": "…", "url": "…", "snippet": "…" },
                  { "n": 2, "kind": "rag", "title": "spec.pdf", "doc_id": "…", "chunk_id": "…", "page": 12, "snippet": "…" }],
  "artifacts":   [{ "id": "…", "type": "html", "title": "Dashboard", "version": 2 }],
  "attachments": [{ "object_key": "…", "mime": "image/png", "name": "chart.png", "size": 48211, "kind": "image", "url": "https://…presigned" }],
  "model": "qwen3-32b",
  "usage": { "prompt_tokens": 812, "completion_tokens": 340, "reasoning_tokens": 120, "ttft_ms": 410 },
  "finish_reason": "stop", "feedback": null, "created_at": "…"
}
```

### Send, edit and regenerate (streaming): `POST /threads/{thread_id}/messages/stream`

Use `thread_id = "new"` to create the thread in the same call. The `message_created` event then returns the real `thread.id`.

```json
// request
{
  "content": "Explain RRF",
  "parent_id": "…"|null,           // where to attach. null = use thread.active_leaf_id (or root)
  "mode": "send" | "edit" | "regenerate",
  "edit_of": "…"?,                 // mode=edit: the user message being replaced. New node becomes its sibling
  "model": "qwen3-32b",
  "persona_id": "…"?,
  "tools": ["web_search", "deep_research", "code_sandbox", "mcp_tools", "canvas"],
  "mcp_exclude": ["<mcp_server_id>"],   // servers to skip for this turn (the persona allow-list still applies)
  "collection_ids": ["…"],         // extra knowledge collections for this turn
  "attachments": [{ "upload_id": "…" }],
  "is_temporary": false,
  "temperature": 0.7?, "top_p": 0.95?
}
```

Rules:

- `mode=send`: parent is `parent_id`, or the active leaf if omitted.
- `mode=edit`: the parent is the **parent of `edit_of`**, so the new user node becomes a sibling. The old subtree is untouched.
- `mode=regenerate`: `parent_id` is the **user message**. No new user node is created, and only a sibling assistant node is added. `content` is ignored.
- Validation: `tools` is intersected with the persona's `enabled_tools` and the model's capabilities, and silently dropped entries are reported in `message_created.dropped_tools`. A model the user may not use returns `403 model_not_allowed`.
- Response: `200 text/event-stream`. Event catalogue and ordering are in doc 03, section 3.8: `message_created`, `agent_step`, `thinking`, `mcp_tool_start`, `mcp_tool_end`, `citation`, `artifact`, `token`, `memory_saved`, `interrupt`, `title`, then exactly one of `done` or `error`. Pre-stream failures (auth, validation, rate limit) return plain JSON errors with a normal status code and **no** stream.
- Tool resolution: the effective MCP tools are the persona's allowed servers (and tools), minus the user's opt-outs and `mcp_exclude`, and only when the model has `supports_tools`. `dropped_tools` in `message_created` lists what was removed and why.

Related endpoints:

| Method and path | Purpose |
|---|---|
| `GET /messages/{id}/stream?last_event_id=N` | Reattach after a dropped connection (replay and live tail) |
| `POST /messages/{id}/cancel` | Stop generation (`202`). Idempotent |
| `POST /messages/{id}/resume` | Body `{ value }`. Resume after an `interrupt` event, streams like the original |
| `PATCH /messages/{id}` | `{ feedback?: -1\|0\|1, feedback_comment? }`. `0` clears it. Content is immutable (edits create siblings) |
| `DELETE /messages/{id}` | Deletes the node and its subtree (`204`). Returns the new `active_leaf_id` in `X-Active-Leaf` |
| `GET /events` | Per-user SSE channel for out-of-band events: `title`, `memory_saved`, `document_status`. Heartbeat every 15 s |

## 5.6 Uploads and attachments (chat)

Chat attachments are uploaded **before** the message is sent, then referenced by `upload_id`.

| Method and path | Request | Response |
|---|---|---|
| `POST /uploads` | `multipart/form-data` with `file` | `201 { upload_id, name, mime, size, kind: "image"\|"pdf"\|"audio"\|"code"\|"doc", url, expires_at }` |
| `DELETE /uploads/{upload_id}` | none | `204`. Only unattached uploads |
| `GET /files/{object_key}` | none | `302` to a presigned MinIO URL (5 min). Ownership is checked first |

Rules:

- Limits (admin configurable): 25 MB per file, 10 files per message. MIME is sniffed server-side (magic bytes), not trusted from the client. Allowed: `image/png|jpeg|webp|gif`, `application/pdf`, office formats, `text/*`, `audio/*`.
- Images are re-encoded (strips EXIF and active content) and passed to vision-capable models as `image_url` parts. If the selected model lacks `supports_vision`, the stream request fails with `422 model_lacks_capability`.
- PDFs and documents attached to a chat are parsed (Docling) into a **per-thread ephemeral collection**, so they use the same hybrid retrieval path as knowledge bases. Audio goes through STT (5.10) and is inserted as text.
- Unattached uploads are deleted after 24 h by the worker.

## 5.7 Personas (Gems, GPTs)

| Method and path | Request | Response |
|---|---|---|
| `GET /personas?scope=mine\|shared\|all` | none | `{ items: [Persona] }`. System personas (`owner_id=null`) are included in `all` |
| `POST /personas` | `PersonaIn` | `201 Persona` |
| `GET /personas/{id}` | none | `200 Persona` |
| `PATCH /personas/{id}` | partial `PersonaIn` | `200 Persona`. Owner or admin only |
| `DELETE /personas/{id}` | none | `204`. Threads using it keep working, with `persona_id` set to null |
| `PUT /personas/{id}/collections` | `{ collection_ids: [uuid] }` | `200 { collection_ids }`. Replaces the pinned knowledge set |
| `PUT /personas/{id}/mcp-servers` | `{ items: [{ server_id, allowed_tools: [string]\|null }] }` | `200 { items }`. Replaces the persona's MCP allow-list. `null` means every tool of that server. Servers the caller cannot see are rejected with `403` |
| `POST /personas/{id}/duplicate` | none | `201 Persona` (copy owned by the caller) |

```json
// PersonaIn
{
  "name": "Code Reviewer", "description": "Strict reviewer", "icon": "🧪",
  "system_prompt": "You are a meticulous reviewer…",
  "default_model": "qwen3-32b", "temperature": 0.2, "top_p": 0.9, "max_tokens": 4096,
  "enabled_tools": ["code_sandbox", "web_search"],
  "conversation_starters": ["Review this diff", "Find security issues"],
  "visibility": "private" | "shared" | "public",
  "collection_ids": ["…"],
  "mcp_servers": [{ "server_id": "…", "allowed_tools": ["read_url"] | null }]
}
```

Rules: `default_model` must be visible to the owner at save time and is re-checked at use time. `shared` and `public` personas expose everything except the owner's private collections. Users can use pinned collections through the persona, but do not gain direct access to them. A persona's `system_prompt` is never returned to non-owners of `shared` personas unless `visibility = "public"`.

## 5.7b MCP server registry

Built-in servers (`web_search`, `rag`, `sandbox`) are seeded rows with `scope = "builtin"`. Admins manage `global` servers, and users manage their own `user` servers (doc 02, 2.5b).

| Method and path | Request | Response |
|---|---|---|
| `GET /mcp-servers` | none | `{ items: [McpServer] }`. Built-in, global, and the caller's own servers. Each item includes the cached `tools` and the caller's `preference` |
| `POST /mcp-servers` | `McpServerIn` | `201 McpServer`. Creates a **user** server (admins may pass `scope: "global"`). Connects once and runs `tools/list` before saving. A failed handshake returns `422 mcp_unreachable` or `422 mcp_auth_failed` and saves nothing |
| `GET /mcp-servers/{id}` | none | `200 McpServer` |
| `PATCH /mcp-servers/{id}` | partial `McpServerIn` | `200 McpServer`. Owner, or admin for global servers. Built-in servers are read-only except `is_enabled` (admin) |
| `DELETE /mcp-servers/{id}` | none | `204`. Cascades to persona links and preferences. Not allowed for built-in servers |
| `POST /mcp-servers/{id}/refresh` | none | `200 McpServer`. Re-runs `tools/list` and updates the cache and health |
| `POST /mcp-servers/{id}/test` | `{ tool, args }` | `200 { status, summary, duration_ms }`. Calls one tool with a short timeout for the "Test" button. Rate limited and audited |
| `PUT /mcp-servers/{id}/preference` | `{ is_enabled: bool }` | `200`. Per-user opt-out or opt-in for a global server (stored in `user_mcp_preferences`) |

```json
// McpServerIn
{
  "name": "github",                      // ^[a-z][a-z0-9_]{1,31}$, becomes the tool prefix: github__create_issue
  "display_name": "GitHub",
  "description": "Issues and pull requests",
  "transport": "streamable_http",        // "streamable_http" | "sse" | "stdio" (stdio: admin only)
  "url": "https://mcp.example.com/mcp",  // http transports
  "command": "npx", "args": ["-y", "@scope/server"], "env": { "TOKEN": "…" },   // stdio only, admin only
  "auth": { "type": "none" | "bearer" | "header", "token": "…", "headers": { "X-Api-Key": "…" } },
  "call_timeout_s": 30, "max_calls_per_run": 20,
  "requires_approval": false             // true: every call asks the user first (interrupt)
}

// McpServer (response). Credentials are never returned.
{
  "id": "…", "scope": "builtin" | "global" | "user", "name": "github", "display_name": "GitHub",
  "transport": "streamable_http", "url": "https://mcp.example.com/mcp",
  "status": "healthy" | "unreachable" | "auth_failed" | "unknown", "last_checked_at": "…", "last_error": null,
  "has_auth": true, "is_enabled": true, "requires_approval": false,
  "tools": [{ "name": "create_issue", "description": "…" }],
  "preference": { "is_enabled": true }
}
```

Rules:

- **URL validation** applies the same SSRF guard as `read_url` (doc 03, 3.2): resolve DNS, reject private, loopback and link-local addresses, and re-check on every connection. An admin can allow-list internal hosts through `app_settings.mcp_allowed_hosts`, because internal MCP servers are a legitimate case for self-hosting.
- **`stdio` servers** run a local process, so only admins can create them, and the database enforces it (`ck_mcp_stdio_scope`). The command runs inside the API container's sandbox profile with a minimal environment.
- **Credentials** are write-only. They are Fernet-encrypted at rest, never returned, and sent only to the server they belong to. The signed tool token is sent only to `builtin` servers.
- **Tool names** are namespaced as `name__tool`. Tool descriptions from non-built-in servers are capped at 1,000 characters and treated as untrusted text.
- Registering or refreshing a server does not make its tools available anywhere by itself. A persona must allow the server through `PUT /personas/{id}/mcp-servers` (5.7).

## 5.8 Knowledge: collections, documents, search

| Method and path | Request | Response |
|---|---|---|
| `GET /collections` | none | `{ items: [{ id, name, description, visibility, document_count, updated_at }] }` |
| `POST /collections` | `{ name, description?, visibility?, settings?: { chunk_size, chunk_overlap } }` | `201 Collection` |
| `PATCH /collections/{id}` | partial | `200 Collection`. Changing `settings` only affects **new** documents |
| `DELETE /collections/{id}` | none | `204`. Cascades to documents, chunks and MinIO objects (async) |
| `GET /collections/{id}/documents?status&cursor` | none | `{ items: [Document], next_cursor }` |
| `POST /collections/{id}/documents` | `multipart/form-data`: `files[]`, optional `metadata` (JSON string) | `202 { items: [{ id, filename, status: "queued" }], skipped: [{ filename, reason: "duplicate" }] }` |
| `POST /collections/{id}/documents/url` | `{ url, metadata? }` | `202 Document`. Fetched through the SSRF-guarded reader (doc 03, 3.2) |
| `GET /documents/{id}` | none | `200 Document` |
| `GET /documents/{id}/chunks?page&limit` | none | `{ items: [{ id, chunk_index, content, page_start, page_end, heading_path }] }` |
| `GET /documents/{id}/file` | none | `302` to a presigned URL |
| `POST /documents/{id}/reindex` | none | `202`. Re-parses and re-embeds. Required after changing the embedding model |
| `PATCH /documents/{id}` | `{ metadata }` | `200 Document` |
| `DELETE /documents/{id}` | none | `204` |
| `POST /search` | `SearchIn` | `200 { items: [Hit] }` |

```json
// Document
{ "id": "…", "collection_id": "…", "filename": "spec.pdf", "mime_type": "application/pdf",
  "size_bytes": 1048576, "status": "queued"|"processing"|"ready"|"failed", "progress": 40,
  "error": null, "page_count": 32, "chunk_count": 118, "metadata": { "tags": ["q4"] }, "created_at": "…" }

// SearchIn
{ "query": "how is RRF computed", "collection_ids": ["…"], "top_k": 8,
  "filters": { "metadata": { "tags": ["q4"] } }, "rerank": false }

// Hit
{ "chunk_id": "…", "document_id": "…", "filename": "spec.pdf", "content": "…",
  "page_start": 12, "page_end": 12, "heading_path": ["3 Methods", "3.2 Fusion"],
  "score": 0.0328, "dense_rank": 2, "sparse_rank": 1 }
```

Rules:

- Ingestion progress is pushed on the per-user channel `GET /events` as `{ event: "document_status", id, status, progress }`. The UI also polls `GET /documents/{id}` as a fallback.
- Duplicate detection is by `content_sha256` within the collection. Duplicates are skipped and reported, not errored.
- `POST /search` resolves `collection_ids` against the caller's access (owner, or `shared`/`public`) and silently drops inaccessible ids. It returns `403` only if none remain.
- A `failed` document keeps its `error` text and can be retried with `reindex`.

## 5.9 Long-term memories

| Method and path | Request | Response |
|---|---|---|
| `GET /memories?category&q&cursor` | none | `{ items: [Memory], next_cursor }` |
| `POST /memories` | `{ content, category? }` | `201 Memory`. Manual add. Deduped by `content_hash` (`409 conflict` on duplicate) |
| `PATCH /memories/{id}` | `{ content?, category?, is_enabled? }` | `200 Memory`. Editing content re-embeds it |
| `DELETE /memories/{id}` | none | `204` |
| `DELETE /memories` | none | `204`. Clears all memories for the user (requires header `X-Confirm: delete-all`) |
| `GET /memories/settings` | none | `{ enabled: bool }` |
| `PUT /memories/settings` | `{ enabled }` | `200`. When `false`, extraction and recall are both skipped |

```json
// Memory
{ "id": "…", "content": "Prefers TypeScript over JavaScript", "category": "preference",
  "is_enabled": true, "source_thread_id": "…"|null, "created_at": "…" }
```

Rules: memories are only ever written by the async extractor (doc 03, 3.12) or by the user. Temporary chats never read or write memories. Every automatic write emits `memory_saved`, so the UI can show an "Undo" toast that calls `DELETE /memories/{id}`.

## 5.10 Voice (STT and TTS)

| Method and path | Request | Response |
|---|---|---|
| `POST /voice/stt` | `multipart/form-data`: `audio` (webm/opus, wav, mp3, m4a), optional `language` | `200 { text, language, duration_s, segments?: [{ start, end, text }] }` |
| `POST /voice/tts` | `{ text? , message_id?, voice?, speed? }` (exactly one of `text` or `message_id`) | `200 audio/mpeg`, chunked stream |
| `GET /voice/voices` | none | `{ items: [{ id, name, language }] }` |

Rules:

- STT: max 10 minutes or 25 MB. Runs on Faster-Whisper, with VAD filtering enabled to skip silence. Dictation in the composer records with `MediaRecorder` and posts the blob when the user stops. Streaming transcription over WebSocket is a later enhancement and is not part of this contract.
- TTS: with `message_id`, the server reads the stored content, strips markdown, code blocks and citation markers, and splits it into sentences. Each sentence is synthesized as it is ready, so playback starts early. Results are cached in MinIO by `sha256(text + voice + speed)`. A `Range`-aware cached response is returned on a repeat.
- Rate limits are per user, and TTS length is capped at 5,000 characters per request.
- Both endpoints record a `usage_events` row (`kind = stt|tts`).

## 5.11 Artifacts

Artifacts are created by the model during a stream (event `artifact`) and stored inside `messages.artifacts`. These endpoints serve the drawer.

| Method and path | Request | Response |
|---|---|---|
| `GET /artifacts/{id}` | none | `200 { id, message_id, type, title, language, versions: [{ version, source, created_at, url? }] }` |
| `GET /artifacts/{id}/versions/{n}` | none | `200 { content }`, or `302` to a presigned URL for large content |
| `POST /artifacts/{id}/versions` | `{ content, source: "user" }` | `201 { version }`. User edits in the drawer, always a new version |
| `GET /artifacts/{id}/download?version=n` | none | The file with a safe `Content-Disposition: attachment` |

Rules: content over 64 KB is stored in MinIO and referenced by `url`. The server injects the **latest** version of each artifact in the active path into the model context on the next turn, so user edits are seen. Artifacts are served with `Content-Type` derived from the stored type and `X-Content-Type-Options: nosniff`, and never rendered inline at the app origin (the drawer uses the sandboxed iframe from doc 04, 4.6).

## 5.12 Admin (role `admin` only)

| Method and path | Request | Response |
|---|---|---|
| `GET /admin/users?q&cursor` | none | `{ items: [{ id, email, display_name, role, is_active, last_login_at }] }` |
| `PATCH /admin/users/{id}` | `{ role?, is_active? }` | `200 User`. An admin cannot demote or deactivate themselves if they are the last admin. Audited |
| `DELETE /admin/users/{id}` | none | `204`. Cascades to all user data |
| `GET /admin/endpoints` | none | `{ items: [{ id, name, provider, base_url, config, is_enabled, has_api_key }] }`. The key is never returned |
| `POST /admin/endpoints` | `{ name, provider: "vertex_ai"\|"openai_compatible", base_url?, config?: { project, location }, api_key? }` | `201`. `vertex_ai` needs no key and no `base_url`: it uses Application Default Credentials and validates with a minimal test call. `openai_compatible` requires `base_url` and validates through the provider's model-list route |
| `PATCH /admin/endpoints/{id}` | partial | `200`. A new `api_key` replaces the old one |
| `DELETE /admin/endpoints/{id}` | none | `204`. Fails with `409` if models still reference it |
| `POST /admin/endpoints/{id}/discover` | none | `200 { models: [{ upstream_name, suggested_capabilities }] }`. For `openai_compatible` endpoints it lists the provider's models. For `vertex_ai` there is no reliable list call, so it returns a curated list of Gemini model names for the admin to pick from |
| `GET /admin/models` | none | `{ items: [Model] }` including hidden models |
| `POST /admin/models` | `{ alias, endpoint_id, upstream_name, display_name, supports_vision, supports_reasoning, supports_tools, context_window, reasoning_format, visibility }` | `201 Model` |
| `PATCH /admin/models/{id}` | partial | `200 Model` |
| `PUT /admin/models/{id}/permissions` | `{ user_ids: [uuid] }` | `200`. Used when `visibility = "restricted"` |
| `DELETE /admin/models/{id}` | none | `204` |
| `GET /admin/settings` | none | `{ items: [{ key, value, is_secret }] }`. Secret values are masked |
| `PUT /admin/settings/{key}` | `{ value }` | `200`. Audited |
| `GET /admin/usage?from&to&group_by=user\|model\|day&user_id&model` | none | `{ series: [{ bucket, prompt_tokens, completion_tokens, reasoning_tokens, requests, errors, p50_ttft_ms }], totals }` |
| `GET /admin/audit?cursor&actor&action` | none | `{ items: [{ id, actor_id, action, target, detail, created_at }] }` |
| `GET /admin/health` | none | `{ db, redis, minio, searxng, stt, tts, endpoints: [{ name, ok, latency_ms }], mcp_servers: [{ name, scope, status, latency_ms, tool_count }] }` |

Notes: `app_settings` keys include `signup_enabled`, `default_model`, `title_model`, `searxng_url`, `max_upload_mb`, `sandbox_enabled`, `sandbox_network_allowed`, `memory_default_enabled`, `mcp_allowed_hosts` (internal hosts that user-registered MCP servers may use), `mcp_user_servers_enabled`, and `rate_limits`. Usage queries read from `usage_events`, and large ranges use a daily rollup table maintained by the worker. Every admin write inserts an `audit_log` row in the same transaction. MCP server management for admins uses the `/mcp-servers` endpoints in 5.7b.

## 5.13 Out-of-band event channel

`GET /events` (SSE, per user) delivers events that can occur outside a chat stream. It uses the same wire format as doc 03, 3.8.

| Event | Payload |
|---|---|
| `title` | `{ thread_id, title }` |
| `memory_saved` | `{ id, content, category, thread_id }` |
| `document_status` | `{ id, collection_id, status, progress, error? }` |
| `thread_updated` | `{ thread_id }`, so other tabs can invalidate their list |

Delivery goes through Redis pub/sub (`user:{id}:events`), so any API replica can serve any user's channel. Events are not replayed, because clients refetch through TanStack Query on reconnect.

Next: [06 — Roadmap and Production Checklists](./06-roadmap-checklists.md)
