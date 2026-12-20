import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.database.models import Base

ROOT = Path(__file__).resolve().parents[2]
POSTGRES_URL = "postgresql+psycopg://user:pass@localhost:5432/claimguard"


def compiled_ddl():
    # --sql compiles the migration without connecting, so this runs where no Postgres exists.
    env = {**os.environ, "DATABASE_URL": POSTGRES_URL, "PYTHONPATH": str(ROOT / "backend")}
    completed = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "backend/alembic.ini", "upgrade", "head", "--sql"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        pytest.fail(f"alembic --sql failed:\n{completed.stderr}")
    return completed.stdout


@pytest.fixture(scope="module")
def ddl():
    return compiled_ddl()


def test_the_migration_compiles_for_postgres(ddl):
    assert "BEGIN;" in ddl
    assert "CREATE TABLE" in ddl


def test_every_table_appears_in_the_postgres_ddl(ddl):
    for table in Base.metadata.tables:
        assert f"CREATE TABLE {table} " in ddl, table


def test_the_ddl_uses_postgres_types(ddl):
    # SQLite accepts almost anything; SERIAL and TIMESTAMP WITH TIME ZONE only appear when
    # the migration is compiled against the Postgres dialect.
    assert "SERIAL NOT NULL" in ddl
    assert "TIMESTAMP WITH TIME ZONE" in ddl


def test_the_ddl_has_no_sqlite_only_constructs(ddl):
    assert "AUTOINCREMENT" not in ddl
    assert "WITHOUT ROWID" not in ddl


def test_the_check_constraints_reach_postgres(ddl):
    assert "ck_investigation_status" in ddl
    assert "ck_prediction_score_range" in ddl


def test_the_unique_prediction_pair_reaches_postgres(ddl):
    # The pair, not the model alone: one model scores many records.
    assert "uq_prediction_model_record" in ddl
    assert "UNIQUE (model_version_id, denial_record_id)" in ddl


def test_a_model_name_and_version_are_unique_together(ddl):
    # Retraining produces version 2 of the same model; the pair must be unique, not the name.
    assert "uq_model_name_version" in ddl
    assert "UNIQUE (name, version)" in ddl
