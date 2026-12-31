# syntax=docker/dockerfile:1.7
# Build from the repo root:  docker build -f docker/backend.Dockerfile .
FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

FROM python:3.12-slim-bookworm AS builder
COPY --from=uv /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app

# 1. Dependency layer: manifests and lockfile only (every workspace member manifest is required by the lock)
COPY pyproject.toml uv.lock ./
COPY backend/pyproject.toml backend/pyproject.toml
COPY mcp_servers/_common/pyproject.toml mcp_servers/_common/pyproject.toml
COPY mcp_servers/web_search/pyproject.toml mcp_servers/web_search/pyproject.toml
COPY mcp_servers/rag/pyproject.toml mcp_servers/rag/pyproject.toml
COPY mcp_servers/sandbox/pyproject.toml mcp_servers/sandbox/pyproject.toml
COPY mcp_servers/bank/pyproject.toml mcp_servers/bank/pyproject.toml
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
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 \
    # Vertex AI authenticates with Application Default Credentials: the attached GCP service account
    # (metadata server) on GCE/GKE/Cloud Run. No API key is baked into the image.
    GOOGLE_GENAI_USE_VERTEXAI=true
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
