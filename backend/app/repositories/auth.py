"""Draft authentication persistence operations; review schema and deployment before use."""

from datetime import datetime
from uuid import UUID

from psycopg import Connection


def find_user_by_email(conn: Connection, email: str) -> dict | None:
    return conn.execute(
        "SELECT * FROM users WHERE email = %s", (email,)
    ).fetchone()


def find_user_by_id(conn: Connection, user_id: UUID) -> dict | None:
    return conn.execute(
        "SELECT * FROM users WHERE id = %s", (user_id,)
    ).fetchone()


def get_active_session(conn: Connection, user_id: UUID, session_id: UUID) -> dict | None:
    return conn.execute(
        """
        SELECT u.*, s.id AS session_id
        FROM sessions s
        JOIN users u ON u.id = s.user_id
        WHERE s.id = %s AND u.id = %s AND u.is_active = TRUE
          AND s.revoked_at IS NULL AND s.expires_at > now()
        """,
        (session_id, user_id),
    ).fetchone()


def create_session(
    conn: Connection,
    session_id: UUID,
    user_id: UUID,
    refresh_hash: str,
    expires_at: datetime,
    user_agent: str,
) -> None:
    conn.execute(
        """
        INSERT INTO sessions (id, user_id, refresh_hash, expires_at, user_agent)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (session_id, user_id, refresh_hash, expires_at, user_agent[:256]),
    )


def lock_session_by_refresh(conn: Connection, refresh_hash: str) -> dict | None:
    return conn.execute(
        """
        SELECT s.*, u.is_active
        FROM sessions s
        JOIN users u ON u.id = s.user_id
        WHERE s.refresh_hash = %s
          AND s.revoked_at IS NULL AND s.expires_at > now()
          AND u.is_active = TRUE
        FOR UPDATE OF s
        """,
        (refresh_hash,),
    ).fetchone()


def rotate_refresh(conn: Connection, session_id: UUID, refresh_hash: str) -> None:
    conn.execute(
        "UPDATE sessions SET refresh_hash = %s WHERE id = %s",
        (refresh_hash, session_id),
    )


def revoke_session(conn: Connection, user_id: UUID, session_id: UUID) -> bool:
    return conn.execute(
        """
        UPDATE sessions SET revoked_at = now()
        WHERE id = %s AND user_id = %s AND revoked_at IS NULL
        RETURNING id
        """,
        (session_id, user_id),
    ).fetchone() is not None


def revoke_all_sessions(conn: Connection, user_id: UUID) -> None:
    conn.execute(
        "UPDATE sessions SET revoked_at = now() WHERE user_id = %s AND revoked_at IS NULL",
        (user_id,),
    )
