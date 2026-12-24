import os
from pathlib import Path

from dotenv import load_dotenv

# Supabase exposes two hosts: a transaction pooler on 6543 for the app, and a direct
# connection on 5432 for DDL. Migrations through the pooler can fail, so they get their own
# variable and fall back to the app URL when it is absent.

APP_ENV = "DATABASE_URL"
MIGRATION_ENV = "DATABASE_URL_DIRECT"
DEFAULT = "sqlite:///./claimguard.db"
ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


def load_env_file(path=None):
    # The app reads .env through pydantic-settings; alembic runs without the app, so it reads
    # the same file here. A variable already in the environment wins.
    load_dotenv(path or ENV_FILE)


def app_url(env=None):
    values = os.environ if env is None else env
    return values.get(APP_ENV, DEFAULT)


def migration_url(env=None):
    # Falls back to the app URL, so a single-variable setup still works locally.
    values = os.environ if env is None else env
    return values.get(MIGRATION_ENV) or app_url(values)
