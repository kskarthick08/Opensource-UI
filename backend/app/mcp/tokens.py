"""Short-lived tool token sent only to built-in MCP servers (doc 00, 0.4; doc 03, 3.3).

The model never sees it. Third-party servers receive only their own stored credentials.
"""
from __future__ import annotations

import time
from typing import Any

import jwt

DEFAULT_TTL_S = 900  # longer than the longest allowed run
ALL_SCOPES = ("web:search", "web:read", "rag:read", "sandbox:run")


def sign_tool_token(
    secret: str,
    *,
    sub: str,
    run: str,
    cols: list[str] | None = None,
    scopes: list[str] | tuple[str, ...] = ALL_SCOPES,
    ttl_s: int = DEFAULT_TTL_S,
    now: float | None = None,
) -> str:
    issued = int(now if now is not None else time.time())
    claims: dict[str, Any] = {
        "sub": sub, "run": run, "cols": list(cols or []), "scopes": list(scopes),
        "iat": issued, "exp": issued + ttl_s,
    }
    return jwt.encode(claims, secret, algorithm="HS256")
