"""Authentication service primitives. Call database operations inside transactions."""

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pyotp
from fastapi import Response
from psycopg import Connection

from app.core.config import get_settings
from app.core.security import (
    create_access_token,
    decrypt_mfa_secret,
    random_token,
    token_digest,
)
from app.repositories import auth as repository

settings = get_settings()
COOKIE_NAME = "workspace_refresh"
COOKIE_PATH = "/api/auth"


def public_user(user: dict) -> dict:
    return {
        "id": str(user["id"]),
        "email": user["email"],
        "display_name": user["display_name"],
        "role": user["role"],
        "avatar_url": None,
    }


def issue_session(conn: Connection, user: dict, user_agent: str) -> tuple[str, str]:
    session_id = uuid4()
    refresh_token = random_token()
    repository.create_session(
        conn,
        session_id,
        user["id"],
        token_digest(refresh_token),
        datetime.now(timezone.utc) + timedelta(days=settings.refresh_days),
        user_agent,
    )
    return create_access_token(user["id"], session_id), refresh_token


def rotate_session(conn: Connection, refresh_token: str) -> tuple[str, str] | None:
    if not refresh_token or len(refresh_token) > 256:
        return None
    session = repository.lock_session_by_refresh(conn, token_digest(refresh_token))
    if not session:
        return None
    next_refresh = random_token()
    repository.rotate_refresh(conn, session["id"], token_digest(next_refresh))
    return create_access_token(session["user_id"], session["id"]), next_refresh


def set_refresh_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=settings.refresh_days * 86400,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path=COOKIE_PATH,
    )


def clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        key=COOKIE_NAME,
        path=COOKIE_PATH,
        secure=settings.cookie_secure,
        httponly=True,
        samesite="strict",
    )


def create_challenge(conn: Connection, user_id: UUID, purpose: str, minutes: int = 10) -> str:
    if purpose not in {"verify_email", "mfa_login", "mfa_enroll", "reset_password"}:
        raise ValueError("Unsupported challenge purpose")
    token = random_token()
    conn.execute(
        """INSERT INTO auth_challenges (token_hash, user_id, purpose, expires_at)
           VALUES (%s, %s, %s, %s)""",
        (token_digest(token), user_id, purpose, datetime.now(timezone.utc) + timedelta(minutes=minutes)),
    )
    return token


def lock_challenge(conn: Connection, token: str, purpose: str) -> dict | None:
    if not token or len(token) > 256:
        return None
    return conn.execute(
        """SELECT * FROM auth_challenges
           WHERE token_hash = %s AND purpose = %s AND consumed_at IS NULL
             AND expires_at > now() AND attempts < 5
           FOR UPDATE""",
        (token_digest(token), purpose),
    ).fetchone()


def fail_challenge(conn: Connection, challenge: dict) -> None:
    conn.execute(
        "UPDATE auth_challenges SET attempts = attempts + 1 WHERE token_hash = %s",
        (challenge["token_hash"],),
    )


def consume_challenge(conn: Connection, challenge: dict) -> None:
    conn.execute(
        "UPDATE auth_challenges SET consumed_at = now() WHERE token_hash = %s",
        (challenge["token_hash"],),
    )


def consume_totp(conn: Connection, user: dict, code: str) -> bool:
    """Accept a valid authenticator code only once. The caller must lock the user row."""
    if not user.get("mfa_secret") or len(code) != 6 or not code.isascii() or not code.isdigit():
        return False
    totp = pyotp.TOTP(decrypt_mfa_secret(user["mfa_secret"]))
    now = datetime.now(timezone.utc)
    current_counter = totp.timecode(now)
    for offset in (-1, 0, 1):
        counter = current_counter + offset
        if counter <= user["mfa_last_counter"]:
            continue
        candidate_time = now + timedelta(seconds=offset * totp.interval)
        if totp.verify(code, for_time=candidate_time):
            conn.execute(
                "UPDATE users SET mfa_last_counter = %s WHERE id = %s",
                (counter, user["id"]),
            )
            return True
    return False
