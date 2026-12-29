from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken
from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    database_url: str = "sqlite:///./ucr_local.db"
    jwt_secret: str
    admin_password_hash: str
    fernet_key: str
    poll_interval_seconds: int = 20
    allowed_origins: str = "http://localhost:5173"
    r2_account_id: str | None = None
    r2_access_key_id: str | None = None
    r2_secret_access_key: str | None = None
    r2_bucket_name: str | None = None

    @field_validator("app_env")
    @classmethod
    def validate_app_env(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"development", "test", "production"}:
            raise ValueError("APP_ENV must be development, test, or production")
        return normalized

    @field_validator("jwt_secret")
    @classmethod
    def validate_jwt_secret(cls, value: str) -> str:
        if len(value) < 32:
            raise ValueError("JWT_SECRET must contain at least 32 characters")
        return value

    @field_validator("poll_interval_seconds")
    @classmethod
    def validate_poll_interval(cls, value: int) -> int:
        if value < 5:
            raise ValueError("POLL_INTERVAL_SECONDS must be at least 5")
        return value

    @model_validator(mode="after")
    def validate_runtime_configuration(self):
        try:
            Fernet(self.fernet_key.encode("ascii"))
        except (ValueError, UnicodeEncodeError, TypeError) as exc:
            raise ValueError("FERNET_KEY must be a valid Fernet key") from exc

        if self.app_env == "production":
            if self.jwt_secret.lower().startswith(("replace-", "change-me", "your-")):
                raise ValueError("Production JWT_SECRET must not be a placeholder")
            if not self.admin_password_hash.startswith(("$2a$", "$2b$", "$2y$")) or len(self.admin_password_hash) != 60:
                raise ValueError("Production ADMIN_PASSWORD_HASH must be a bcrypt hash")
            if not self.database_url.lower().startswith(("postgresql://", "postgresql+")):
                raise ValueError("Production DATABASE_URL must use PostgreSQL")
            origins = self.cors_origins
            if not origins or "*" in origins:
                raise ValueError("Production ALLOWED_ORIGINS must list explicit origins; wildcard is not allowed")

        return self

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
