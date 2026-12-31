# syntax=docker/dockerfile:1.7
# Build from the repo root:  docker build -f docker/worker.Dockerfile .
# Same workspace pattern as backend.Dockerfile, plus the heavy `ingest` group (Docling + PyTorch).
FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

FROM python:3.12-slim-bookworm AS builder
COPY --from=uv /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY backend/pyproject.toml backend/pyproject.toml
COPY mcp_servers/_common/pyproject.toml mcp_servers/_common/pyproject.toml
COPY mcp_servers/web_search/pyproject.toml mcp_servers/web_search/pyproject.toml
COPY mcp_servers/rag/pyproject.toml mcp_servers/rag/pyproject.toml
COPY mcp_servers/sandbox/pyproject.toml mcp_servers/sandbox/pyproject.toml
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-workspace --package moa-backend --group ingest

COPY backend/ backend/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package moa-backend --group ingest

FROM python:3.12-slim-bookworm AS runtime
# libgl/glib are needed by Docling's image pipeline (OpenCV)
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --create-home app
WORKDIR /app
COPY --from=builder --chown=app:app /app /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 \
    HF_HOME=/models/hf DOCLING_ARTIFACTS_PATH=/models/docling \
    GOOGLE_GENAI_USE_VERTEXAI=true
# Bake model weights at build time so the first ingestion does not download them.
# The embedding model itself is served by Vertex AI (no local weights needed).
RUN mkdir -p /models && chown app:app /models
USER app
RUN python -c "from docling.utils.model_downloader import download_models; download_models()" || true
CMD ["arq", "app.worker.settings.WorkerSettings"]
