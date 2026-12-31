from functools import lru_cache
from urllib.parse import urlparse

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = "development"
    database_url: SecretStr
    jwt_secret: SecretStr
    mfa_encryption_key: SecretStr
    public_origin: str = "http://localhost:8080"
    cookie_secure: bool = False
    dev_skip_mfa: bool = False
    bootstrap_dev_users: bool = False
    vertex_dev_enabled: bool = False
    dev_user_email: str = "user@localhost.test"
    dev_user_password: SecretStr = SecretStr("")
    dev_admin_email: str = "admin@localhost.test"
    dev_admin_password: SecretStr = SecretStr("")
    smtp_host: str = ""
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_from: str = ""
    smtp_starttls: bool = True
    access_minutes: int = Field(default=15, ge=1, le=60)
    refresh_days: int = Field(default=7, ge=1, le=30)

    @model_validator(mode="after")
    def validate_security(self):
        from cryptography.fernet import Fernet

        if self.environment not in {"development", "production"}:
            raise ValueError("ENVIRONMENT must be development or production")
        if len(self.jwt_secret.get_secret_value().encode()) < 32:
            raise ValueError("JWT_SECRET must contain at least 32 bytes")
        try:
            Fernet(self.mfa_encryption_key.get_secret_value().encode())
        except (ValueError, TypeError) as exc:
            raise ValueError("MFA_ENCRYPTION_KEY must be a valid Fernet key") from exc
        origin = urlparse(self.public_origin)
        if origin.scheme not in {"http", "https"} or not origin.netloc or origin.path not in {"", "/"} or origin.query or origin.fragment or origin.username or origin.password:
            raise ValueError("PUBLIC_ORIGIN must be an HTTP(S) origin")
        self.public_origin = self.public_origin.rstrip("/")
        if self.environment == "production":
            if origin.scheme != "https" or not self.cookie_secure:
                raise ValueError("Production requires HTTPS and secure cookies")
            if self.dev_skip_mfa or self.bootstrap_dev_users or self.vertex_dev_enabled:
                raise ValueError("Development shortcuts are forbidden in production")
            if not self.smtp_host or not self.smtp_from or not self.smtp_starttls:
                raise ValueError("Production requires SMTP with STARTTLS and a sender address")
        if self.vertex_dev_enabled and not self.bootstrap_dev_users:
            raise ValueError("Development Vertex access requires bootstrapped development users")
        if self.bootstrap_dev_users:
            if len(self.dev_user_password.get_secret_value()) < 12 or len(self.dev_admin_password.get_secret_value()) < 12:
                raise ValueError("Development account passwords must have at least 12 characters")
            if self.dev_user_email.lower() == self.dev_admin_email.lower():
                raise ValueError("Development accounts must use distinct emails")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
