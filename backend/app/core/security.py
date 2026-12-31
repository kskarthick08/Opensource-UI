"""Password hashing, access JWTs, opaque refresh tokens and login lockout (doc 05, 5.2)."""
from __future__ import annotations

import hashlib
import secrets
import time
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

ACCESS_TTL_S = 900  # 15 minutes
REFRESH_TTL_S = 7 * 86400
ROTATION_GRACE_S = 10  # a just-rotated token is not treated as theft inside this window

_ph = PasswordHasher()
# Verified against when the email is unknown, so timing does not reveal whether an account exists.
_DUMMY_HASH = _ph.hash("not-a-real-password")


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(stored_hash: str | None, password: str) -> bool:
    try:
        return _ph.verify(stored_hash or _DUMMY_HASH, password) and stored_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def create_access_token(secret: str, user_id: str, role: str, ttl_s: int = ACCESS_TTL_S) -> str:
    now = int(time.time())
    return jwt.encode({"sub": str(user_id), "role": role, "iat": now, "exp": now + ttl_s}, secret, algorithm="HS256")


def decode_access_token(secret: str, token: str) -> dict[str, Any]:
    """Raises jwt.PyJWTError when the token is missing, expired or forged."""
    return jwt.decode(token, secret, algorithms=["HS256"], options={"require": ["exp", "sub"]})


def new_refresh_token() -> tuple[str, bytes]:
    """Return (opaque token for the cookie, sha256 digest stored in the database)."""
    token = secrets.token_urlsafe(48)
    return token, hash_refresh_token(token)


def hash_refresh_token(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


class LoginLimiter:
    """Five failures per key within the window locks it out briefly. In-process: Redis replaces it with replicas."""

    def __init__(self, max_failures: int = 5, window_s: int = 900) -> None:
        self.max_failures, self.window_s = max_failures, window_s
        self._fails: dict[str, list[float]] = {}

    def _recent(self, key: str) -> list[float]:
        cutoff = time.monotonic() - self.window_s
        recent = [t for t in self._fails.get(key, []) if t > cutoff]
        self._fails[key] = recent
        return recent

    def locked(self, key: str) -> bool:
        return len(self._recent(key)) >= self.max_failures

    def record_failure(self, key: str) -> None:
        self._recent(key).append(time.monotonic())

    def reset(self, key: str) -> None:
        self._fails.pop(key, None)
