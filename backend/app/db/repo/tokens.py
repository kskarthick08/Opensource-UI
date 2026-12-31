"""Refresh-token persistence: rotation with reuse detection (doc 02, 2.2 and doc 05, 5.2)."""
from __future__ import annotations

import uuid
from typing import Any
from uuid import UUID

import psycopg

from app.core.security import REFRESH_TTL_S, ROTATION_GRACE_S, new_refresh_token


class InvalidRefresh(Exception):
    """The presented refresh token cannot be used (unknown, expired, revoked, reused or inside the grace window)."""


async def issue(
    conn: psycopg.AsyncConnection[Any],
    user_id: UUID | str,
    *,
    family_id: UUID | str | None = None,
    user_agent: str | None = None,
    ip: str | None = None,
) -> tuple[str, UUID | str]:
    """Create a refresh token. Returns (opaque token for the cookie, family id)."""
    token, digest = new_refresh_token()
    family = family_id or uuid.uuid4()
    await conn.execute(
        """INSERT INTO refresh_tokens (user_id, family_id, token_hash, expires_at, user_agent, ip)
           VALUES (%s, %s, %s, now() + make_interval(secs => %s), %s, %s::inet)""",
        (user_id, family, digest, REFRESH_TTL_S, user_agent, ip),
    )
    return token, family


async def revoke_family(conn: psycopg.AsyncConnection[Any], family_id: UUID | str) -> None:
    await conn.execute(
        "UPDATE refresh_tokens SET revoked_at = now() WHERE family_id = %s AND revoked_at IS NULL", (family_id,)
    )


async def revoke_all_for_user(conn: psycopg.AsyncConnection[Any], user_id: UUID | str) -> None:
    await conn.execute(
        "UPDATE refresh_tokens SET revoked_at = now() WHERE user_id = %s AND revoked_at IS NULL", (user_id,)
    )


async def revoke_by_token_hash(conn: psycopg.AsyncConnection[Any], digest: bytes) -> None:
    cur = await conn.execute("SELECT family_id FROM refresh_tokens WHERE token_hash = %s", (digest,))
    row = await cur.fetchone()
    if row:
        await revoke_family(conn, row["family_id"])


async def rotate(
    conn: psycopg.AsyncConnection[Any],
    digest: bytes,
    *,
    user_agent: str | None = None,
    ip: str | None = None,
) -> tuple[str, UUID | str, UUID | str]:
    """Exchange a refresh token for a new one in the same family. Returns (new token, user_id, family_id).

    Presenting an already-rotated token revokes the whole family (theft signal), except inside the short grace
    window where concurrent tabs may legitimately race. Raises InvalidRefresh otherwise.
    """
    failure: str | None = None
    result: tuple[str, UUID | str, UUID | str] | None = None
    # Never raise inside the transaction: that would roll back the family revocation below.
    async with conn.transaction():
        cur = await conn.execute(
            """SELECT id, user_id, family_id, revoked_at, rotated_at,
                      expires_at < now() AS expired,
                      (rotated_at IS NOT NULL AND rotated_at > now() - make_interval(secs => %s)) AS in_grace
                 FROM refresh_tokens WHERE token_hash = %s FOR UPDATE""",
            (ROTATION_GRACE_S, digest),
        )
        row = await cur.fetchone()
        if row is None or row["revoked_at"] is not None or row["expired"]:
            failure = "unknown, revoked or expired"
        elif row["rotated_at"] is not None:
            if not row["in_grace"]:
                await revoke_family(conn, row["family_id"])  # reuse detected: kill every token in the family
            failure = "already rotated"
        else:
            await conn.execute("UPDATE refresh_tokens SET rotated_at = now() WHERE id = %s", (row["id"],))
            token, _ = await issue(conn, row["user_id"], family_id=row["family_id"], user_agent=user_agent, ip=ip)
            result = (token, row["user_id"], row["family_id"])
    if failure is not None or result is None:
        raise InvalidRefresh(failure or "invalid")
    return result
