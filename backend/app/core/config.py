"""Typed settings read from the environment (names match docker-compose.yml and .env.example)."""
from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    app_env: str = "development"
    log_level: str = "INFO"
    signup_enabled: bool = True

    # Secrets: required, no defaults, so a misconfigured deployment fails at startup.
    jwt_secret: str = Field(min_length=8)
    fernet_key: str = Field(min_length=8)
    tool_token_secret: str = Field(min_length=8)

    # Postgres (psycopg 3, plain SQL)
    database_url: str
    checkpoint_dsn: str

    redis_url: str = "redis://redis:6379/0"

    minio_endpoint: str = "minio:9000"
    minio_access_key: str = ""
    minio_secret_key: str = ""
    minio_bucket: str = "moa"
    minio_secure: bool = False

    # Voice services (doc 01 Flow F): OpenAI-compatible HTTP servers on the internal network.
    stt_url: str = "http://stt:8000"
    tts_url: str = "http://tts:8880"
    stt_model: str = "Systran/faster-whisper-small"
    tts_model: str = "kokoro"
    tts_default_voice: str = "af_heart"

    # Vertex AI via Application Default Credentials: no API key.
    google_cloud_project: str = ""
    google_cloud_location: str = "us-central1"
    embedding_model: str = "text-embedding-005"  # 768-d, must match vector(768) in backend/sql

    # Langfuse observability (self-hosted or cloud; leave placeholder values to disable)
    langfuse_enabled: bool = False
    langfuse_public_key: str = "pk-lf-placeholder"
    langfuse_secret_key: str = "sk-lf-placeholder"
    langfuse_host: str = "http://langfuse:3000"

    # Email (SMTP; leave empty to disable email verification)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "noreply@moa.local"
    app_base_url: str = "http://localhost"

    # 4D Diligence: confidence gate threshold (0.0 = disabled, never trigger HITL)
    discernment_confidence_threshold: float = 0.0

    # BigQuery (optional — for AML analytics persistence)
    google_cloud_bigquery_dataset: str = ""

    # AML pipeline settings
    aml_investigation_model: str = "gemini-2.0-flash"
    aml_drafting_model: str = "gemini-2.0-flash"
    aml_orchestrator_model: str = "gemini-2.0-flash"
    aml_validation_max_retries: int = 3

    # Demo user (seeded on startup; leave empty in production)
    demo_user_password: str = ""


@lru_cache
def get_settings() -> Settings:
    """Load settings on first use, so importing this module never requires a full environment."""
    return Settings()  # type: ignore[call-arg]  # values come from the environment
