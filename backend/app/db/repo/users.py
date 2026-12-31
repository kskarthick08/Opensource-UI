"""User persistence. Phase 2: real accounts. `ensure_dev_user` stays for tests and local tooling."""
from __future__ import annotations

from typing import Any
from uuid import UUID

import psycopg

DEV_EMAIL = "dev@local"
PUBLIC_COLS = "id, email, display_name, role, is_active, avatar_url, settings, last_login_at, created_at"


async def ensure_dev_user(conn: psycopg.AsyncConnection[Any]) -> dict[str, Any]:
    """Return the dev user, creating it (as admin, with an unusable password hash) on first use."""
    cur = await conn.execute(
        """INSERT INTO users (email, display_name, password_hash, role)
           VALUES (%s, 'Dev User', '!disabled', 'admin')
           ON CONFLICT (email) DO UPDATE SET email = EXCLUDED.email
           RETURNING id, email, display_name, role, settings""",
        (DEV_EMAIL,),
    )
    return await cur.fetchone()  # type: ignore[return-value]


async def count_users(conn: psycopg.AsyncConnection[Any]) -> int:
    cur = await conn.execute("SELECT count(*) AS n FROM users WHERE email <> %s", (DEV_EMAIL,))
    return (await cur.fetchone())["n"]  # type: ignore[index]


async def create_user(
    conn: psycopg.AsyncConnection[Any], *, email: str, display_name: str, password_hash: str, role: str = "user"
) -> dict[str, Any]:
    cur = await conn.execute(
        f"""INSERT INTO users (email, display_name, password_hash, role)
            VALUES (%s, %s, %s, %s::user_role) RETURNING {PUBLIC_COLS}""",
        (email, display_name, password_hash, role),
    )
    return await cur.fetchone()  # type: ignore[return-value]


async def get_by_email(conn: psycopg.AsyncConnection[Any], email: str) -> dict[str, Any] | None:
    cur = await conn.execute(f"SELECT {PUBLIC_COLS}, password_hash FROM users WHERE email = %s", (email,))
    return await cur.fetchone()


async def get_by_id(conn: psycopg.AsyncConnection[Any], user_id: UUID | str) -> dict[str, Any] | None:
    cur = await conn.execute(f"SELECT {PUBLIC_COLS} FROM users WHERE id = %s", (user_id,))
    return await cur.fetchone()


async def get_password_hash(conn: psycopg.AsyncConnection[Any], user_id: UUID | str) -> str | None:
    cur = await conn.execute("SELECT password_hash FROM users WHERE id = %s", (user_id,))
    row = await cur.fetchone()
    return row["password_hash"] if row else None


async def set_password(conn: psycopg.AsyncConnection[Any], user_id: UUID | str, password_hash: str) -> None:
    await conn.execute(
        "UPDATE users SET password_hash = %s, updated_at = now() WHERE id = %s", (password_hash, user_id)
    )


async def touch_login(conn: psycopg.AsyncConnection[Any], user_id: UUID | str) -> None:
    await conn.execute("UPDATE users SET last_login_at = now() WHERE id = %s", (user_id,))


async def update_profile(
    conn: psycopg.AsyncConnection[Any],
    user_id: UUID | str,
    *,
    display_name: str | None = None,
    avatar_url: str | None = None,
    settings: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Partial profile update. `settings` is merged into the existing JSON, not replaced."""
    from psycopg.types.json import Jsonb

    cur = await conn.execute(
        f"""UPDATE users SET
                display_name = COALESCE(%s, display_name),
                avatar_url   = COALESCE(%s, avatar_url),
                settings     = CASE WHEN %s::jsonb IS NULL THEN settings ELSE settings || %s::jsonb END,
                updated_at   = now()
             WHERE id = %s RETURNING {PUBLIC_COLS}""",
        (display_name, avatar_url, Jsonb(settings) if settings is not None else None,
         Jsonb(settings) if settings is not None else None, user_id),
    )
    return await cur.fetchone()
