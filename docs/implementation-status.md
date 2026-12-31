# Implementation status

The numbered documents describe the target architecture, not the current implementation.
Follow the phased roadmap in `06-roadmap-checklists.md`; the phase 1 exit gate has not
been met.

## Workspace foundation

- The root `pyproject.toml`, `.python-version` and `uv.lock` define a Python 3.12
  workspace containing the existing `opensource-ui-backend` project and four MCP
  packages.
- The existing backend remains unpackaged and uses `app.main:app`, synchronous
  psycopg and its existing `backend/migrations/` schema. It is not the backend
  described by the target architecture.
- `docker/backend.Dockerfile` installs the backend dependency closure from the root
  lockfile and preserves the existing entry point and startup migrations.
  `docker-compose.yml` uses this image. Its configuration was validated, but a
  complete running Compose stack has not been tested.
- The prior `backend/uv.lock` and `backend/Dockerfile` remain for the existing
  backend-local workflow. Consequently, the single-lockfile migration is not yet
  complete; do not assume these lockfiles are interchangeable.
- The common MCP package contains tool-token verification and envelope types. The
  web-search, RAG and sandbox packages are **scaffolds only**: they have no server
  entry points, must not be deployed as working services and do not provide tools.
  FastMCP is constrained to the 2.x major version used by the blueprint.
- `backend/app/stream/` contains a think-tag splitter and a coalescing outbox.
  These are tested standalone primitives, not yet connected to the existing SSE
  executor or API.
- The existing authenticated sidebar can search thread titles and saved message
  contents through `/api/chat/threads?q=...`. Results are scoped to the caller and
  limited to the first 100. This is not the documented cursor-paginated search API.
- Cancelling an active existing run saves non-empty partial output as an assistant
  message and marks it as stopped in the message list. This still uses the existing
  run-based cancellation API, not the documented message-based SSE protocol.

## Verification

- `uv lock --check` and `uv sync --frozen --all-packages --group dev` passed
  after restricting FastMCP to 2.x.
- Focused tests for shared auth, streaming primitives and existing offline graph/task
  code passed (111 tests, 11 subtests). Ruff checks passed for the new MCP and
  streaming files.
- The root-context backend image was built against the current lockfile and its
  API module imported in a network-isolated Linux container. This does not validate
  startup migrations, database access, or the running Compose stack.
- The thread HTTP isolation test and nine database integration tests, including
  partial cancellation and idempotency, passed against disposable PostgreSQL in
  Linux containers. The frontend production build and 11 existing frontend tests
  passed. A browser smoke test against the in-memory mock verified message-content
  search and the empty-results state; it logged an uninvestigated HTTP 500.
  Stop and keyboard behavior have not been browser-tested against the real backend.
  The full backend suite and browser end-to-end behavior remain unverified;
  Windows application-control policy blocks the host psycopg binary DLL.

## Remaining work

1. Finish phase 1: reconcile the existing schema and API with the documented
   message tree, durable SSE/reconnect and cancellation contract; migrate the UI
   without discarding existing behavior; verify the complete exit gate.
2. Complete the lockfile transition and update all local scripts and image builds
   together, then remove the legacy lockfile only after validating those workflows.
3. Implement and validate auth, personas, model visibility and memory as described
   in phase 2, reconciling them with the existing authentication implementation.
4. Implement the MCP registry and web-search service with the documented trust
   boundaries and SSRF protection, then RAG/Deep Research, sandbox, artifacts and
   voice in phases 3–5. The package scaffolds do not provide these features.
5. Add CI, integration and end-to-end coverage and complete the production
   readiness checklist. Validate Vertex AI with real ADC and a permitted project.

Do not enable production traffic or expose scaffolded services based on this
foundation alone.
