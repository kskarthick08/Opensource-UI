"""Tests for built-in MCP tool-token verification."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from moa_mcp_common import auth

SECRET = "test-only-secret-that-is-long-enough"


def token(**overrides):
    payload = {
        "sub": "user-1",
        "run": "run-1",
        "cols": ["collection-1"],
        "scopes": ["rag:read"],
        "exp": datetime.now(UTC) + timedelta(minutes=2),
    }
    payload.update(overrides)
    return jwt.encode(payload, SECRET, algorithm="HS256")


def headers(monkeypatch, value):
    monkeypatch.setattr(auth, "get_http_headers", lambda: {"authorization": value})


def test_valid_token(monkeypatch):
    headers(monkeypatch, f"Bearer {token()}")
    result = auth.claims(SECRET)
    assert result["sub"] == "user-1"
    assert result["cols"] == ["collection-1"]
    assert result["scopes"] == ["rag:read"]


@pytest.mark.parametrize("header", ["", "Basic abc", "Bearer ", "abc"])
def test_missing_bearer_token_is_rejected(monkeypatch, header):
    headers(monkeypatch, header)
    with pytest.raises(jwt.InvalidTokenError):
        auth.claims(SECRET)


def test_wrong_signature_is_rejected(monkeypatch):
    headers(monkeypatch, f"Bearer {token()}")
    with pytest.raises(jwt.InvalidTokenError):
        auth.claims("wrong-secret-that-is-long-enough")


def test_expired_token_is_rejected(monkeypatch):
    headers(monkeypatch, f"Bearer {token(exp=datetime.now(UTC) - timedelta(seconds=1))}")
    with pytest.raises(jwt.ExpiredSignatureError):
        auth.claims(SECRET)


@pytest.mark.parametrize("field", ["sub", "run", "cols", "scopes", "exp"])
def test_missing_claim_is_rejected(monkeypatch, field):
    payload = {
        "sub": "user-1",
        "run": "run-1",
        "cols": [],
        "scopes": [],
        "exp": datetime.now(UTC) + timedelta(minutes=2),
    }
    del payload[field]
    headers(monkeypatch, f"Bearer {jwt.encode(payload, SECRET, algorithm='HS256')}")
    with pytest.raises(jwt.InvalidTokenError):
        auth.claims(SECRET)


@pytest.mark.parametrize(("field", "value"), [("cols", "all"), ("scopes", [1]), ("run", "")])
def test_invalid_claim_types_are_rejected(monkeypatch, field, value):
    headers(monkeypatch, f"Bearer {token(**{field: value})}")
    with pytest.raises(jwt.InvalidTokenError):
        auth.claims(SECRET)
