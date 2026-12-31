"""Authenticated per-user provider configuration and text generation."""

import re
from typing import Literal

from cryptography.exceptions import InvalidTag
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, SecretStr, field_validator

from app.api.dependencies import enforce_rate_limit, require_user
from app.core.config import get_settings
from app.db.session import pool
from app.services.llm import VERTEX_MODEL, ProviderError, decrypt_key, encrypt_key, generate, generate_vertex

router = APIRouter(prefix="/api/llm", tags=["llm"])
Provider = Literal["openai", "anthropic", "gemini"]
GenerationProvider = Literal["openai", "anthropic", "gemini", "vertex_dev"]


def vertex_allowed(user: dict) -> bool:
    settings = get_settings()
    return (
        settings.environment == "development"
        and settings.bootstrap_dev_users
        and settings.vertex_dev_enabled
        and user.get("role") == "user"
        and user.get("email", "").strip().lower() == settings.dev_user_email.strip().lower()
    )


class ProviderSettings(BaseModel):
    api_key: SecretStr | None = None
    models: list[str] = Field(min_length=1, max_length=20)

    @field_validator("api_key")
    @classmethod
    def validate_key(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None:
            key = value.get_secret_value()
            if not 1 <= len(key) <= 4096 or not key.isascii() or not all(33 <= ord(c) <= 126 for c in key):
                raise ValueError("Invalid API key format")
        return value

    @field_validator("models")
    @classmethod
    def validate_models(cls, value: list[str]) -> list[str]:
        models = [model.strip() for model in value]
        if any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}", model) for model in models):
            raise ValueError("Invalid model identifier")
        if len(set(models)) != len(models):
            raise ValueError("Duplicate model identifier")
        return models


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=12000)


class GenerationRequest(BaseModel):
    provider: GenerationProvider
    model: str = Field(min_length=1, max_length=128)
    messages: list[Message] = Field(min_length=1, max_length=30)


@router.get("/providers")
def list_providers(user: dict = Depends(require_user)):
    with pool.connection() as conn:
        rows = conn.execute(
            "SELECT provider, models FROM llm_provider_settings WHERE user_id = %s ORDER BY provider",
            (user["id"],),
        ).fetchall()
    providers = [{"provider": row["provider"], "models": row["models"], "configured": True} for row in rows]
    if vertex_allowed(user):
        providers.append({"provider": "vertex_dev", "models": [VERTEX_MODEL], "configured": True})
    return {"providers": providers}


@router.put("/providers/{provider}")
def save_provider(provider: Provider, body: ProviderSettings, user: dict = Depends(require_user)):
    enforce_rate_limit(f"llm-settings:{user['id']}", 30)
    with pool.connection() as conn:
        existing = conn.execute(
            "SELECT encrypted_api_key FROM llm_provider_settings WHERE user_id = %s AND provider = %s FOR UPDATE",
            (user["id"], provider),
        ).fetchone()
        if body.api_key is None and existing is None:
            raise HTTPException(422, "An API key is required for a new provider.")
        encrypted = (
            encrypt_key(user["id"], provider, body.api_key.get_secret_value())
            if body.api_key is not None else existing["encrypted_api_key"]
        )
        conn.execute(
            """INSERT INTO llm_provider_settings (user_id, provider, encrypted_api_key, models)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT (user_id, provider) DO UPDATE
               SET encrypted_api_key = EXCLUDED.encrypted_api_key,
                   models = EXCLUDED.models, updated_at = now()""",
            (user["id"], provider, encrypted, body.models),
        )
    return {"provider": provider, "models": body.models, "configured": True}


@router.delete("/providers/{provider}", status_code=204)
def delete_provider(provider: Provider, user: dict = Depends(require_user)):
    enforce_rate_limit(f"llm-settings:{user['id']}", 30)
    with pool.connection() as conn:
        conn.execute("DELETE FROM llm_provider_settings WHERE user_id = %s AND provider = %s", (user["id"], provider))


@router.post("/generate")
def generate_response(body: GenerationRequest, request: Request, user: dict = Depends(require_user)):
    enforce_rate_limit(f"llm-generate:{user['id']}", 20)
    if (body.messages[0].role != "user" or body.messages[-1].role != "user" or
            any(a.role == b.role for a, b in zip(body.messages, body.messages[1:])) or
            sum(len(message.content) for message in body.messages) > 60000):
        raise HTTPException(422, "Invalid conversation.")
    if body.provider == "vertex_dev":
        if not vertex_allowed(user) or body.model != VERTEX_MODEL:
            raise HTTPException(403, "Vertex development access is not available.")
        try:
            return {"text": generate_vertex([message.model_dump() for message in body.messages])}
        except ProviderError:
            raise HTTPException(502, "Vertex request failed. Check ADC, project permissions, and model availability.") from None
    with pool.connection() as conn:
        row = conn.execute(
            "SELECT encrypted_api_key, models FROM llm_provider_settings WHERE user_id = %s AND provider = %s",
            (user["id"], body.provider),
        ).fetchone()
    if not row or body.model not in row["models"]:
        raise HTTPException(400, "Select one of your configured models.")
    try:
        api_key = decrypt_key(user["id"], body.provider, row["encrypted_api_key"])
        text = generate(body.provider, body.model, api_key, [message.model_dump() for message in body.messages])
    except (ProviderError, InvalidTag, ValueError, UnicodeError):
        raise HTTPException(502, "Provider request failed. Check your key, model and provider account.") from None
    return {"text": text}
