"""Shared authentication and throttling dependencies."""

from datetime import datetime, timezone
from uuid import UUID

import jwt
from fastapi import HTTPException, Request

from app.core.security import decode_access_token, token_digest
from app.db.session import pool
from app.repositories.auth import get_active_session


def require_user(request: Request) -> dict:
    header = request.headers.get("authorization", "")
    scheme, separator, token = header.partition(" ")
    if scheme.lower() != "bearer" or not separator or not token or len(token) > 4096:
        raise HTTPException(status_code=401, detail="Authentication required")
    try:
        claims = decode_access_token(token)
        user_id = UUID(claims["sub"])
        session_id = UUID(claims["sid"])
    except (jwt.InvalidTokenError, ValueError, TypeError):
        raise HTTPException(status_code=401, detail="Authentication required") from None
    with pool.connection() as conn:
        user = get_active_session(conn, user_id, session_id)
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user


def enforce_rate_limit(scope: str, limit: int) -> None:
    """Increment a fixed one-minute window in its own committed transaction."""
    window = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    with pool.connection() as conn:
        row = conn.execute(
            """
            INSERT INTO rate_limits (scope, window_start, attempts)
            VALUES (%s, %s, 1)
            ON CONFLICT (scope, window_start)
            DO UPDATE SET attempts = rate_limits.attempts + 1
            RETURNING attempts
            """,
            (token_digest(scope), window),
        ).fetchone()
    if row["attempts"] > limit:
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Try again later.",
            headers={"Retry-After": "60"},
        )


def client_address(request: Request) -> str:
    return request.client.host if request.client else "unknown"
