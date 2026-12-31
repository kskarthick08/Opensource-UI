"""FastAPI dependencies and the shared Deps container (pools, graph, run registry, auth)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import jwt
from fastapi import Depends, Request
from psycopg_pool import AsyncConnectionPool

from app.agents.context import LlmFactory
from app.core.errors import ApiError
from app.core.security import LoginLimiter, decode_access_token
from app.db.repo import users as users_repo
from app.services.bus import MemoryBus
from app.stream.run import RunRegistry


@dataclass
class Deps:
    pool: AsyncConnectionPool
    graph: Any
    runs: RunRegistry
    llm_factory: LlmFactory
    jwt_secret: str = ""
    fernet_key: str = ""
    tool_token_secret: str = ""
    signup_enabled: bool = True
    queue: Any = None  # app.worker.queue.ArqQueue / NullQueue: enqueue(name, *args), never raises
    limiter: LoginLimiter = field(default_factory=LoginLimiter)
    bus: Any = field(default_factory=MemoryBus)  # app.services.bus: RedisBus in production
    extras: dict[str, Any] = field(default_factory=dict)


def get_deps(request: Request) -> Deps:
    return request.app.state.deps


def _bearer(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    return header[7:].strip() if header.lower().startswith("bearer ") else None


async def current_user(request: Request, deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    """Authenticate the access JWT and load the user. Every route that touches user data depends on this."""
    token = _bearer(request)
    if not token:
        raise ApiError(401, "unauthorized", "Missing access token")
    try:
        claims = decode_access_token(deps.jwt_secret, token)
    except jwt.PyJWTError as exc:
        raise ApiError(401, "unauthorized", "Invalid or expired access token") from exc
    async with deps.pool.connection() as conn:
        user = await users_repo.get_by_id(conn, claims["sub"])
    if user is None or not user["is_active"]:
        raise ApiError(401, "unauthorized", "Account not found or disabled")
    return user


def rate_limit(bucket: str, limit: int, window_s: int = 60, *, per: str = "user"):
    """Dependency factory: `limit` requests per `window_s` per user (or per client IP). 429 with Retry-After."""

    async def dep(request: Request, deps: Deps = Depends(get_deps)) -> None:
        if per == "user":
            subject = _bearer(request) and _subject_of(deps, request)
        else:
            subject = request.client.host if request.client else "unknown"
        if not subject:
            subject = request.client.host if request.client else "unknown"
        count = await deps.bus.incr_window(f"rl:{bucket}:{subject}", window_s)
        if count > limit:
            raise ApiError(429, "rate_limited", "Too many requests. Try again shortly.",
                           headers={"Retry-After": str(window_s)})

    return dep


def _subject_of(deps: Deps, request: Request) -> str | None:
    """User id from the access token without a DB hit. Invalid tokens fall back to the IP bucket."""
    try:
        return str(decode_access_token(deps.jwt_secret, _bearer(request) or "")["sub"])
    except Exception:  # noqa: BLE001
        return None


async def require_admin(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    if user["role"] != "admin":
        raise ApiError(403, "forbidden", "Admin only")
    return user
