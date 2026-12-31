# 00 — Monorepo and `uv` Workspace

One repository, one lockfile. `backend/` and every MCP server are members of a single `uv` workspace, so versions of shared libraries (`fastmcp`, `httpx`, `pydantic`) cannot drift between the API and the tool servers.

## 0.1 Directory layout

```
moa-chat/
├── pyproject.toml            # virtual workspace root: members, dependency groups, ruff, pytest
├── uv.lock                   # single lockfile for all Python members (commit it)
├── .python-version           # 3.12
├── .env.example
├── docker-compose.yml
├── docker-compose.dev.yml    # bind mounts, uvicorn --reload, vite dev server
├── infra/
│   ├── nginx/nginx.conf
│   ├── postgres/init/        # first-start scripts (creates the read-only rag role)
│   └── searxng/settings.yml  # json format enabled
├── docker/
│   ├── backend.Dockerfile
│   ├── worker.Dockerfile
│   ├── mcp.Dockerfile        # one parametrized image for all MCP servers
│   ├── frontend.Dockerfile   # node build, then nginx static
│   └── sandbox.Dockerfile    # image the sandbox MCP server spawns per run
├── backend/                  # uv member: FastAPI + LangGraph + ARQ worker
│   ├── pyproject.toml
│   ├── sql/                  # plain SQL migrations (0001_core.sql, ...) applied by app/db/migrate.py
│   ├── app/
│   │   ├── main.py           # FastAPI factory, lifespan (pools, checkpointer, MCP registry)
│   │   ├── core/             # config.py (pydantic-settings), security.py, deps.py, logging.py
│   │   ├── db/               # pool.py (psycopg AsyncConnectionPool), migrate.py, repo/*.py (plain SQL, no ORM)
│   │   ├── api/              # auth.py, threads.py, stream.py, personas.py, mcp_servers.py,
│   │   │                     # collections.py, memories.py, voice.py, artifacts.py, admin.py
│   │   ├── agents/           # state.py, graph.py, supervisor.py, research.py, rag.py,
│   │   │                     # coding.py, synthesizer.py, tool_node.py, llm.py, emit.py
│   │   ├── mcp/              # registry.py, client.py, builtin.py, ssrf.py, schemas.py
│   │   ├── stream/           # outbox.py, mapper.py, run.py, runner.py, think_splitter.py
│   │   ├── rag/              # chunking.py, embed.py, search.py
│   │   ├── worker/           # settings.py (ARQ WorkerSettings), jobs.py
│   │   └── services/         # storage.py (MinIO), stt.py, tts.py, memory.py
│   └── tests/                # pytest, async
├── mcp_servers/
│   ├── _common/              # uv member: shared helpers (auth middleware, logging, schemas)
│   │   └── pyproject.toml
│   ├── web_search/           # uv member: SearXNG + read_url (SSRF guarded)
│   │   ├── pyproject.toml
│   │   └── src/web_search_mcp/server.py
│   ├── rag/                  # uv member: hybrid retriever over pgvector
│   │   ├── pyproject.toml
│   │   └── src/rag_mcp/server.py
│   └── sandbox/              # uv member: python runner (Docker or E2B backend)
│       ├── pyproject.toml
│       └── src/sandbox_mcp/server.py
├── frontend/                 # Vite + React 19 + TS (npm or pnpm, separate from uv)
│   ├── package.json
│   └── src/{stores,lib,features,components,routes}/
└── docs/
```

Rules: MCP servers never import from `backend/`. They are standalone processes that receive the caller's identity as a signed header (0.4) and talk to Postgres or MinIO themselves where needed. Anything shared goes in `mcp_servers/_common`.

## 0.2 Root `pyproject.toml` (virtual workspace)

```toml
# pyproject.toml (no [project] table: this root is a virtual workspace, it is not installed itself)
[tool.uv.workspace]
members = ["backend", "mcp_servers/*"]

[dependency-groups]
dev = [
  "pytest>=8.3",
  "pytest-asyncio>=0.24",
  "pytest-cov>=5.0",
  "httpx>=0.27",
  "asgi-lifespan>=2.1",
  "testcontainers[postgres,redis]>=4.8",
  "ruff>=0.8",
  "mypy>=1.13",
]

[tool.ruff]
line-length = 110
target-version = "py312"

[tool.ruff.lint]
select = ["E", "F", "I", "UP", "B", "ASYNC", "S", "RUF"]
ignore = ["S101"]                      # asserts are fine in tests

[tool.ruff.lint.per-file-ignores]
"**/tests/**" = ["S"]

[tool.pytest.ini_options]
asyncio_mode = "auto"
asyncio_default_fixture_loop_scope = "function"
testpaths = ["backend/tests", "mcp_servers"]
addopts = "-ra --strict-markers"
markers = ["integration: needs Postgres/Redis (testcontainers)", "e2e: needs the full Compose stack"]
```

Note: `mcp_servers/*` matches `_common`, `web_search`, `rag` and `sandbox`. Any directory without a `pyproject.toml` makes `uv lock` fail, so keep only members there.

## 0.3 Member `pyproject.toml` files

```toml
# backend/pyproject.toml
[project]
name = "moa-backend"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
  "fastapi>=0.115", "uvicorn[standard]>=0.32", "pydantic-settings>=2.6",
  # Postgres: native psycopg 3 (async + pool), plain SQL, no ORM. pgvector registers its psycopg adapter.
  "psycopg[binary,pool]>=3.2", "pgvector>=0.3.6",
  # LLM: Vertex AI through Application Default Credentials (no API key)
  "langgraph>=0.2.60", "langgraph-checkpoint-postgres>=2.0",
  "langchain-core>=0.3", "langchain-google-vertexai>=2.0", "google-auth>=2.35", "google-cloud-aiplatform>=1.70",
  "langchain-mcp-adapters>=0.1", "fastmcp>=2.3", "mcp>=1.9",
  "redis>=5.2", "arq>=0.26", "minio>=7.2",
  "pyjwt>=2.10", "argon2-cffi>=23.1", "cryptography>=43", "python-multipart>=0.0.17",
  "httpx>=0.27", "orjson>=3.10", "structlog>=24.4",
]

[dependency-groups]
ingest = ["docling>=2.10"]            # heavy: only installed in the worker image
voice  = ["faster-whisper>=1.1"]      # only if STT runs in-process instead of a separate service

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["app"]
```

```toml
# mcp_servers/web_search/pyproject.toml
[project]
name = "moa-mcp-web-search"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = ["fastmcp>=2.3", "httpx>=0.27", "selectolax>=0.3", "playwright>=1.49", "moa-mcp-common"]

[tool.uv.sources]
moa-mcp-common = { workspace = true }

[project.scripts]
web-search-mcp = "web_search_mcp.server:main"

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/web_search_mcp"]
```

The `rag` and `sandbox` members follow the same shape. `rag` adds `psycopg[binary,pool]`, `pgvector` and `httpx`; the query embedding comes from Vertex AI, so it will also need `google-auth` and `google-cloud-aiplatform` once the embedding client is written. `sandbox` adds `aiodocker` and `minio`.

```toml
# mcp_servers/_common/pyproject.toml
[project]
name = "moa-mcp-common"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = ["fastmcp>=2.3", "pyjwt>=2.10", "structlog>=24.4", "pydantic>=2.9"]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/moa_mcp_common"]
```

The backend does **not** depend on the MCP server packages. It talks to them over the network (streamable HTTP, or stdio for local dev), exactly like it talks to a third-party MCP server. That keeps the built-in tools and user-registered tools on one code path.

## 0.4 Identity propagation to MCP servers

MCP servers must know who is calling (the RAG server scopes by collection, the sandbox server meters usage), but they must not trust a client-supplied user id.

1. The backend signs a short-lived **tool token** (JWT, HS256 or EdDSA) per run: `{ sub: user_id, run: assistant_message_id, cols: [allowed collection ids], scopes: ["rag:read", "sandbox:run"], exp }`. The TTL must cover the longest allowed run: about 120 s for plain tool use, 15 minutes when Deep Research is enabled (doc 03, 3.3).
2. It is sent as `Authorization: Bearer <tool-token>` on every call to **built-in** servers. A shared FastMCP middleware in `moa_mcp_common` verifies it and exposes the claims to tools through the request context.
3. **Third-party servers never receive the tool token.** They get only the credentials the admin configured for that server (static bearer or custom headers, stored Fernet-encrypted), so a user-registered server cannot replay the token against built-in servers.
4. Because `MultiServerMCPClient` fixes its headers when it is built, the backend constructs a **per-run client** (cheap for streamable HTTP, which opens sessions lazily) rather than sharing one global client. Details are in the MCP integration doc.

```python
# mcp_servers/_common/src/moa_mcp_common/auth.py
import jwt
from fastmcp.server.dependencies import get_http_headers

def claims(secret: str) -> dict:
    token = get_http_headers().get("authorization", "").removeprefix("Bearer ").strip()
    return jwt.decode(token, secret, algorithms=["HS256"], options={"require": ["exp", "sub"]})
```

## 0.5 Dockerfiles (multi-stage, `uv sync --frozen`)

The build context is the **repo root** for every Python image, because `uv sync --frozen` needs the root `uv.lock` and the member `pyproject.toml` files. Dependencies are installed in a layer that depends only on manifests and the lockfile, so source edits do not invalidate the dependency cache.

```dockerfile
# docker/backend.Dockerfile   (build: docker build -f docker/backend.Dockerfile .)
FROM ghcr.io/astral-sh/uv:0.14.0 AS uv
FROM python:3.12-slim-bookworm AS builder
COPY --from=uv /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app

# 1. Dependency layer: manifests and lockfile only
COPY pyproject.toml uv.lock ./
COPY backend/pyproject.toml backend/pyproject.toml
COPY mcp_servers/_common/pyproject.toml mcp_servers/_common/pyproject.toml
COPY mcp_servers/web_search/pyproject.toml mcp_servers/web_search/pyproject.toml
COPY mcp_servers/rag/pyproject.toml mcp_servers/rag/pyproject.toml
COPY mcp_servers/sandbox/pyproject.toml mcp_servers/sandbox/pyproject.toml
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-workspace --package moa-backend

# 2. Source layer
COPY backend/ backend/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package moa-backend

FROM python:3.12-slim-bookworm AS runtime
RUN useradd --system --uid 10001 --create-home app
WORKDIR /app
COPY --from=builder --chown=app:app /app /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
```

Notes:

- `--no-install-workspace` skips all workspace members in the dependency layer, which is what makes that layer cacheable. `--package moa-backend` installs only that member's dependency closure, so the API image does not carry Playwright or `aiodocker`.
- The worker image reuses the same file with `--group ingest` (Docling and its models) and `CMD ["arq", "app.worker.settings.WorkerSettings"]`. Download Docling and embedding model weights at build time into a cache dir, so the first ingestion does not fetch them.
- Migrations run as a one-shot Compose service (`command: python -m app.db.migrate`, plain SQL from `backend/sql/`) that `api` depends on with `condition: service_completed_successfully`.

```dockerfile
# docker/mcp.Dockerfile   (docker build -f docker/mcp.Dockerfile --build-arg MCP_PACKAGE=moa-mcp-web-search .)
FROM ghcr.io/astral-sh/uv:0.14.0 AS uv
FROM python:3.12-slim-bookworm AS builder
COPY --from=uv /uv /uvx /bin/
ARG MCP_PACKAGE
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY backend/pyproject.toml backend/pyproject.toml
COPY mcp_servers/ mcp_servers/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package ${MCP_PACKAGE}

FROM python:3.12-slim-bookworm
RUN useradd --system --uid 10001 --create-home app
WORKDIR /app
COPY --from=builder --chown=app:app /app /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 MCP_HOST=0.0.0.0 MCP_PORT=8100
USER app
EXPOSE 8100
ARG MCP_ENTRYPOINT
ENV MCP_ENTRYPOINT=${MCP_ENTRYPOINT}
CMD ["sh", "-c", "exec $MCP_ENTRYPOINT"]     # e.g. web-search-mcp (a [project.scripts] entry)
```

The Playwright variant (`web_search`) additionally runs `playwright install --with-deps chromium` in the builder stage. Pin the server to its own network without access to internal services (see doc 01).

```dockerfile
# docker/frontend.Dockerfile
FROM node:22-alpine AS build
WORKDIR /app
COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN corepack enable && pnpm install --frozen-lockfile
COPY frontend/ ./
RUN pnpm build

FROM nginx:1.27-alpine
COPY --from=build /app/dist /usr/share/nginx/html
COPY infra/nginx/nginx.conf /etc/nginx/conf.d/default.conf
```

Compose wiring for the MCP servers (built-in, internal network only, no published ports):

```yaml
services:
  mcp-web-search:
    build: { context: ., dockerfile: docker/mcp.Dockerfile,
             args: { MCP_PACKAGE: moa-mcp-web-search, MCP_ENTRYPOINT: web-search-mcp } }
    environment: { TOOL_TOKEN_SECRET: ${TOOL_TOKEN_SECRET}, SEARXNG_URL: http://searxng:8080 }
    networks: [backend, egress]          # egress only for this server (public web fetch)
  mcp-rag:
    build: { context: ., dockerfile: docker/mcp.Dockerfile,
             args: { MCP_PACKAGE: moa-mcp-rag, MCP_ENTRYPOINT: rag-mcp } }
    environment: { TOOL_TOKEN_SECRET: ${TOOL_TOKEN_SECRET}, DATABASE_URL: ${RAG_DATABASE_URL} }   # read-only DB role
    networks: [backend]
  mcp-sandbox:
    build: { context: ., dockerfile: docker/mcp.Dockerfile,
             args: { MCP_PACKAGE: moa-mcp-sandbox, MCP_ENTRYPOINT: sandbox-mcp } }
    environment: { TOOL_TOKEN_SECRET: ${TOOL_TOKEN_SECRET}, SANDBOX_IMAGE: moa-sandbox:latest }
    networks: [sandbox]                  # reachable from api only; see hardening note in doc 01
```

Use a **read-only Postgres role** for `mcp-rag`, restricted to `SELECT` on `document_chunks`, `documents` and `collections`. The tool token's `cols` claim is the only source of truth for which collections a query may touch, and the query must filter by it.

## 0.6 Daily commands and CI

```bash
uv sync --all-packages --group dev       # install everything (api, all MCP servers, dev tools)
uv sync --package moa-backend --group ingest   # worker dependencies only
uv lock                                   # regenerate uv.lock after editing any pyproject
uv lock --check                           # CI: fails if the lock is out of date

uv run --package moa-backend uvicorn app.main:create_app --factory --reload
uv run --package moa-mcp-web-search web-search-mcp          # run one MCP server locally (stdio or HTTP via env)
uv run --package moa-backend arq app.worker.settings.WorkerSettings
uv run --package moa-backend python -m app.db.migrate      # apply backend/sql/*.sql (needs MIGRATE_DSN)

uv run ruff check . && uv run ruff format --check .
uv run mypy backend/app mcp_servers
uv run pytest -m "not integration and not e2e"
uv run pytest -m integration              # needs Docker for testcontainers
uv add --package moa-backend httpx        # add a dependency to one member
uv add --dev ruff                         # add to the root dev group
```

CI order: `uv lock --check`, ruff, mypy, unit tests, integration tests (testcontainers), build images with `uv sync --frozen`, then Trivy and `pip-audit` (`uv export --frozen | pip-audit -r /dev/stdin`). The frontend job runs `pnpm install --frozen-lockfile`, `tsc --noEmit`, `vitest` and `playwright test`.

Pitfalls specific to this layout:

| Pitfall | Fix |
|---|---|
| `uv sync` in a workspace installs only the root or the current member | Use `--all-packages` locally, `--package <name>` in images |
| Docker build breaks because a member `pyproject.toml` was not copied before `uv sync --frozen` | Copy **every** member manifest in the dependency layer (the lock references all of them) |
| `uv.lock` drifts from `pyproject` and `--frozen` silently builds old versions | CI runs `uv lock --check`. Never run `uv sync` without `--frozen` in images |
| Directory under `mcp_servers/` without a `pyproject.toml` breaks `uv lock` | Keep only members there, put scratch files elsewhere |
| Two members pin incompatible `fastmcp` ranges | One lock resolves for all members, so keep the range in `_common` and let members inherit it |
| Docling pulls PyTorch (GBs) into the API image | Keep it in the `ingest` group and install only in the worker image |
