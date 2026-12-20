import pytest
from pydantic import ValidationError

from app.core.settings import Settings

URL = "postgresql+psycopg://user:pass@localhost:5432/claimguard"
TOKEN = "a-token-long-enough-to-pass"
ORIGINS = ["http://localhost:8501"]


def make(**overrides):
    # Field names, not environment names: pydantic maps env vars to fields itself.
    base = {"database_url": URL, "api_token": TOKEN, "cors_origins": ORIGINS}
    return Settings(_env_file=None, **{**base, **overrides})


def test_valid_settings_load_with_defaults():
    settings = make()

    assert settings.app_env == "development"
    assert settings.mlflow_tracking_uri == "file:./mlruns"
    assert settings.max_upload_mb == 50
    assert settings.cors_origins == ORIGINS


def test_settings_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("API_TOKEN", TOKEN)
    monkeypatch.setenv("CORS_ORIGINS", '["http://localhost:8501"]')

    settings = Settings(_env_file=None)

    assert settings.database_url == URL
    assert settings.cors_origins == ORIGINS


def test_database_url_is_required():
    with pytest.raises(ValidationError, match="database_url"):
        Settings(_env_file=None, api_token=TOKEN, cors_origins=ORIGINS)


def test_api_token_is_required():
    with pytest.raises(ValidationError, match="api_token"):
        Settings(_env_file=None, database_url=URL, cors_origins=ORIGINS)


def test_cors_origins_is_required():
    with pytest.raises(ValidationError, match="cors_origins"):
        Settings(_env_file=None, database_url=URL, api_token=TOKEN)


def test_a_sqlite_url_is_rejected():
    # The project targets PostgreSQL; a SQLite URL would pass tests and fail deployment.
    with pytest.raises(ValidationError, match="postgresql"):
        make(database_url="sqlite:///./test.db")


def test_an_empty_origin_list_is_rejected():
    with pytest.raises(ValidationError, match="at least one origin"):
        make(cors_origins=[])


def test_a_short_token_is_rejected():
    with pytest.raises(ValidationError, match="at least 16 characters"):
        make(api_token="short")


def test_upload_limit_can_be_overridden():
    assert make(max_upload_mb="10").max_upload_mb == 10


def test_get_settings_is_cached(monkeypatch):
    from app.core import settings as module

    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("API_TOKEN", TOKEN)
    monkeypatch.setenv("CORS_ORIGINS", '["http://localhost:8501"]')
    module.get_settings.cache_clear()

    first = module.get_settings()
    second = module.get_settings()

    assert first is second
    module.get_settings.cache_clear()
