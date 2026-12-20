from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Read from environment or .env; unknown variables are ignored so the same file
    # can carry variables other tools need.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"
    database_url: str
    api_token: str
    # No default: an empty list is a misconfiguration, not a safe fallback.
    cors_origins: list[str]
    mlflow_tracking_uri: str = "file:./mlruns"
    artifact_dir: Path = Path("ml/artifacts")
    max_upload_mb: int = 50
    log_level: str = "INFO"

    @field_validator("database_url")
    @classmethod
    def must_be_postgres(cls, value):
        # The project targets PostgreSQL only; a SQLite URL would silently pass tests
        # and fail in deployment.
        if not value.startswith("postgresql"):
            raise ValueError("database_url must be a postgresql:// URL")
        return value

    @field_validator("cors_origins")
    @classmethod
    def must_name_an_origin(cls, value):
        # Refusing to start beats defaulting to a permissive policy.
        if not value:
            raise ValueError("cors_origins must list at least one origin")
        return value

    @field_validator("api_token")
    @classmethod
    def token_must_not_be_short(cls, value):
        # A placeholder token is worse than none, because it looks like protection.
        if len(value) < 16:
            raise ValueError("api_token must be at least 16 characters")
        return value


@lru_cache
def get_settings():
    # Cached so the environment is parsed once per process.
    return Settings()
