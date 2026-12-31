import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

import jwt
from cryptography.fernet import Fernet
from pwdlib import PasswordHash

from app.core.config import get_settings

settings = get_settings()
password_hasher = PasswordHash.recommended()


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def random_token() -> str:
    return secrets.token_urlsafe(32)


def encrypt_mfa_secret(secret: str) -> str:
    key = settings.mfa_encryption_key.get_secret_value().encode("ascii")
    return Fernet(key).encrypt(secret.encode("utf-8")).decode("ascii")


def decrypt_mfa_secret(ciphertext: str) -> str:
    key = settings.mfa_encryption_key.get_secret_value().encode("ascii")
    return Fernet(key).decrypt(ciphertext.encode("ascii")).decode("utf-8")


def create_access_token(user_id: UUID, session_id: UUID) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": str(user_id),
            "sid": str(session_id),
            "iat": now,
            "nbf": now,
            "exp": now + timedelta(minutes=settings.access_minutes),
            "iss": "opensource-ui-auth",
            "aud": "opensource-ui",
            "jti": secrets.token_urlsafe(16),
            "typ": "access",
        },
        settings.jwt_secret.get_secret_value(),
        algorithm="HS256",
    )


def decode_access_token(token: str) -> dict:
    claims = jwt.decode(
        token,
        settings.jwt_secret.get_secret_value(),
        algorithms=["HS256"],
        audience="opensource-ui",
        issuer="opensource-ui-auth",
        options={"require": ["sub", "sid", "iat", "nbf", "exp", "iss", "aud", "jti", "typ"]},
    )
    if claims["typ"] != "access":
        raise jwt.InvalidTokenError("Invalid token type")
    try:
        UUID(claims["sub"])
        UUID(claims["sid"])
    except (ValueError, TypeError, AttributeError) as exc:
        raise jwt.InvalidTokenError("Invalid token claims") from exc
    return claims
