"""Verification of the short-lived tool token the backend sends to built-in MCP servers (docs/00, 0.4)."""
from __future__ import annotations

import os
from typing import Any

import jwt
from fastmcp.server.dependencies import get_http_headers


def claims(secret: str | None = None) -> dict[str, Any]:
    """Decode and verify the caller's tool token. Raises jwt.PyJWTError if missing, expired or forged."""
    secret = secret or os.environ["TOOL_TOKEN_SECRET"]
    # FastMCP strips `authorization` from get_http_headers() unless it is explicitly included.
    token = get_http_headers(include={"authorization"}).get("authorization", "").removeprefix("Bearer ").strip()
    return jwt.decode(token, secret, algorithms=["HS256"], options={"require": ["exp", "sub"]})
