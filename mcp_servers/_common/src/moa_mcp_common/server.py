"""Shared FastMCP server bootstrap: /healthz route and streamable-HTTP runner for built-in servers."""
from __future__ import annotations

import os

from fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import JSONResponse


def build_server(name: str) -> FastMCP:
    """Create a FastMCP server with a /healthz route (used by the mcp.Dockerfile HEALTHCHECK)."""
    mcp = FastMCP(name)

    @mcp.custom_route("/healthz", methods=["GET"])
    async def healthz(_: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "server": name})

    return mcp


def run_http(mcp: FastMCP) -> None:
    """Serve over streamable HTTP at /mcp on MCP_HOST:MCP_PORT (defaults match the Dockerfile)."""
    mcp.run(
        transport="streamable-http",
        host=os.environ.get("MCP_HOST", "0.0.0.0"),  # noqa: S104 - container-internal network only
        port=int(os.environ.get("MCP_PORT", "8100")),
    )
