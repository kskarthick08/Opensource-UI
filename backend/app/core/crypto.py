"""Fernet encryption for stored credentials (endpoint API keys, MCP credentials). Never returned to clients."""
from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken


def _fernet(key: str) -> Fernet:
    try:
        return Fernet(key.encode())  # a proper urlsafe-base64 32-byte key
    except (ValueError, TypeError):
        # Passphrase-style FERNET_KEY: derive a stable 32-byte key from it.
        return Fernet(base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest()))


def encrypt(key: str, plaintext: str) -> bytes:
    return _fernet(key).encrypt(plaintext.encode())


def decrypt(key: str, ciphertext: bytes) -> str | None:
    try:
        return _fernet(key).decrypt(bytes(ciphertext)).decode()
    except InvalidToken:
        return None
