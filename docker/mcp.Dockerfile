# syntax=docker/dockerfile:1.7
# One parametrized image for every built-in MCP server. Build from the repo root:
#   docker build -f docker/mcp.Dockerfile \
#     --build-arg MCP_PACKAGE=moa-mcp-web-search --build-arg MCP_ENTRYPOINT=web-search-mcp \
#     --build-arg INSTALL_PLAYWRIGHT=true .
FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

FROM python:3.12-slim-bookworm AS builder
COPY --from=uv /uv /uvx /bin/
ARG MCP_PACKAGE
ARG INSTALL_PLAYWRIGHT=false
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers
WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY backend/pyproject.toml backend/pyproject.toml
COPY mcp_servers/ mcp_servers/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package ${MCP_PACKAGE}
# Always create the directory so the runtime COPY works for servers without Playwright
RUN mkdir -p /opt/pw-browsers
# Chromium only for the web_search server (read_url fallback for JS-heavy pages)
# The Playwright node driver links against libatomic, which the slim base image does not include.
RUN if [ "$INSTALL_PLAYWRIGHT" = "true" ]; then \
      apt-get update && apt-get install -y --no-install-recommends libatomic1 && rm -rf /var/lib/apt/lists/* \
      && /app/.venv/bin/playwright install --with-deps chromium; \
    fi

FROM python:3.12-slim-bookworm AS runtime
ARG MCP_ENTRYPOINT
ARG INSTALL_PLAYWRIGHT=false
RUN useradd --system --uid 10001 --create-home app
WORKDIR /app
COPY --from=builder --chown=app:app /app /app
# Browsers and their system libraries come from the builder (--with-deps installs apt packages there).
# Re-run the dependency install in the runtime stage only when Playwright is requested.
COPY --from=builder /opt/pw-browsers /opt/pw-browsers
RUN if [ "$INSTALL_PLAYWRIGHT" = "true" ]; then \
      apt-get update && apt-get install -y --no-install-recommends libatomic1 \
      && /app/.venv/bin/playwright install-deps chromium; \
    fi && rm -rf /var/lib/apt/lists/*
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 \
    MCP_HOST=0.0.0.0 MCP_PORT=8100 MCP_ENTRYPOINT=${MCP_ENTRYPOINT} \
    PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers
USER app
EXPOSE 8100
HEALTHCHECK --interval=15s --timeout=3s --retries=5 \
  CMD python -c "import urllib.request,os; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"MCP_PORT\"]}/healthz')" || exit 1
CMD ["sh", "-c", "exec $MCP_ENTRYPOINT"]
