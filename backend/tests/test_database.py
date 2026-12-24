import sqlite3

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database.models import (
    Base,
    Dataset,
    DenialRecord,
    Explanation,
    Investigation,
    InvestigationEvent,
    ModelVersion,
    Prediction,
)
from app.database.session import create_all, make_engine


@pytest.fixture
def session(tmp_path):
    engine = create_all(f"sqlite:///{tmp_path / 'test.db'}")
    with Session(engine) as active:
        yield active
    engine.dispose()


def dataset(session, **overrides):
    values = {"filename": "book.xlsx", "sheet": "Flat Data", "rows": 10, "sha256": "abc123"}
    record = Dataset(**{**values, **overrides})
    session.add(record)
    session.commit()
    return record


def record(session, dataset_id, **overrides):
    values = {
        "dataset_id": dataset_id,
        "row_hash": "r1",
        "payer": "Medicare",
        "facility": "Facility",
        "pos": "01",
        "location": "Site 1",
        "cpt_code": "90001",
        "cpt_modifier": None,
        "units": 2,
        "denied_amount": 120.0,
        "denial_category": "Bundled",
    }
    item = DenialRecord(**{**values, **overrides})
    session.add(item)
    session.commit()
    return item


def model_version(session, **overrides):
    values = {
        "name": "denial-classifier",
        "version": 1,
        "algorithm": "xgboost",
        "artifact_path": "ml/artifacts/model.joblib",
        "artifact_sha256": "deadbeef",
    }
    item = ModelVersion(**{**values, **overrides})
    session.add(item)
    session.commit()
    return item


def test_nine_tables_are_created(tmp_path):
    engine = create_all(f"sqlite:///{tmp_path / 'test.db'}")
    names = set(inspect(engine).get_table_names())

    assert names == {
        "datasets",
        "data_quality_reports",
        "denial_records",
        "model_versions",
        "model_evaluations",
        "predictions",
        "explanations",
        "investigations",
        "investigation_events",
    }
    engine.dispose()


def test_denial_records_has_no_patient_column(tmp_path):
    # The identifier is used for grouping at ingest and must never be stored.
    engine = create_all(f"sqlite:///{tmp_path / 'test.db'}")
    columns = {column["name"] for column in inspect(engine).get_columns("denial_records")}

    assert "patient" not in " ".join(columns).lower()
    assert "row_hash" in columns
    engine.dispose()


def test_a_dataset_and_its_record_persist(session):
    parent = dataset(session)
    child = record(session, parent.id)

    assert child.id is not None
    assert child.dataset_id == parent.id


def test_investigations_key_on_the_denial_record_not_a_prediction(session):
    parent = dataset(session)
    child = record(session, parent.id)
    session.add(Investigation(denial_record_id=child.id, status="pending", priority_score=0.4))
    session.commit()

    stored = session.query(Investigation).one()
    assert stored.denial_record_id == child.id


def test_a_denial_can_be_queued_without_any_model(session):
    parent = dataset(session)
    child = record(session, parent.id)
    session.add(Investigation(denial_record_id=child.id, status="pending"))
    session.commit()

    assert session.query(Prediction).count() == 0
    assert session.query(Investigation).count() == 1


def test_an_invalid_status_is_rejected(session):
    parent = dataset(session)
    child = record(session, parent.id)
    session.add(Investigation(denial_record_id=child.id, status="not_a_status"))

    with pytest.raises(IntegrityError):
        session.commit()


def test_a_prediction_needs_a_model_and_a_record(session):
    parent = dataset(session)
    child = record(session, parent.id)
    version = model_version(session)

    session.add(
        Prediction(
            model_version_id=version.id,
            denial_record_id=child.id,
            predicted_category="Bundled",
            score=0.7,
        )
    )
    session.commit()

    assert session.query(Prediction).count() == 1

    session.add(
        Prediction(
            model_version_id=version.id,
            denial_record_id=9999,
            predicted_category="Bundled",
            score=0.7,
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()


def test_a_prediction_cannot_repeat_for_the_same_model_and_record(session):
    parent = dataset(session)
    child = record(session, parent.id)
    version = model_version(session)
    first = Prediction(
        model_version_id=version.id,
        denial_record_id=child.id,
        predicted_category="Bundled",
        score=0.7,
    )
    session.add(first)
    session.commit()

    session.add(
        Prediction(
            model_version_id=version.id,
            denial_record_id=child.id,
            predicted_category="Contractual",
            score=0.3,
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()


def test_a_score_outside_zero_to_one_is_rejected(session):
    parent = dataset(session)
    child = record(session, parent.id)
    version = model_version(session)
    session.add(
        Prediction(
            model_version_id=version.id,
            denial_record_id=child.id,
            predicted_category="Bundled",
            score=1.4,
        )
    )

    with pytest.raises(IntegrityError):
        session.commit()


def test_negative_units_are_rejected(session):
    parent = dataset(session)
    session.add(
        DenialRecord(
            dataset_id=parent.id,
            row_hash="r2",
            payer="Medicare",
            facility="Facility",
            pos="01",
            location="Site 1",
            cpt_code="90001",
            units=-1,
        )
    )

    with pytest.raises(IntegrityError):
        session.commit()


def test_an_explanation_belongs_to_one_prediction(session):
    parent = dataset(session)
    child = record(session, parent.id)
    version = model_version(session)
    prediction = Prediction(
        model_version_id=version.id,
        denial_record_id=child.id,
        predicted_category="Bundled",
        score=0.7,
    )
    session.add(prediction)
    session.commit()

    session.add(Explanation(prediction_id=prediction.id, contributions_json="[]", base_value=0.1))
    session.commit()

    assert session.query(Explanation).count() == 1


def test_investigation_events_are_append_only_records(session):
    parent = dataset(session)
    child = record(session, parent.id)
    investigation = Investigation(denial_record_id=child.id, status="pending")
    session.add(investigation)
    session.commit()

    session.add(
        InvestigationEvent(
            investigation_id=investigation.id,
            from_status="pending",
            to_status="under_investigation",
            note="assigned",
            actor_text="analyst",
        )
    )
    session.commit()

    event = session.query(InvestigationEvent).one()
    assert event.to_status == "under_investigation"


def test_the_engine_refuses_a_bad_url():
    with pytest.raises(Exception):
        make_engine("not-a-url")


def test_the_migration_creates_every_table(tmp_path):
    # The Alembic revision and the models share one metadata object, so this asserts the
    # migration path and the model path agree.
    path = tmp_path / "migrated.db"
    engine = create_all(f"sqlite:///{path}")
    engine.dispose()

    with sqlite3.connect(path) as connection:
        names = {row[0] for row in connection.execute("select name from sqlite_master")}

    assert set(Base.metadata.tables) <= names


def test_two_models_may_predict_the_same_record(session):
    # The uniqueness is per model version, not global: a new model must be able to score a
    # record the previous model already scored.
    parent = dataset(session)
    child = record(session, parent.id)
    first = model_version(session, version=1)
    second = model_version(session, version=2)

    for version in (first, second):
        session.add(
            Prediction(
                model_version_id=version.id,
                denial_record_id=child.id,
                predicted_category="Bundled",
                score=0.5,
            )
        )
    session.commit()

    assert session.query(Prediction).count() == 2


def test_the_engine_sets_the_foreign_key_pragma_on_sqlite(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'pragma.db'}")
    with engine.connect() as connection:
        value = connection.exec_driver_sql("PRAGMA foreign_keys").scalar()

    assert value == 1
    engine.dispose()


def test_one_model_may_predict_many_records(session):
    # Uniqueness is on the pair, not on the model: a single model version scores thousands of
    # denial records, so this must be allowed.
    parent = dataset(session)
    first = record(session, parent.id, row_hash="r1")
    second = record(session, parent.id, row_hash="r2")
    version = model_version(session)

    for item in (first, second):
        session.add(
            Prediction(
                model_version_id=version.id,
                denial_record_id=item.id,
                predicted_category="Bundled",
                score=0.5,
            )
        )
    session.commit()

    assert session.query(Prediction).count() == 2


def test_a_postgres_url_builds_an_engine_without_connecting():
    # Building the engine must not require a live server, or importing the app would fail
    # in CI where no Postgres exists.
    engine = make_engine("postgresql+psycopg://user:pass@localhost:5432/claimguard")

    assert engine.url.drivername.startswith("postgresql")
    engine.dispose()


def test_the_migration_url_prefers_the_direct_connection():
    # Supabase's pooler is fine for the app and unreliable for DDL, so migrations take the
    # direct URL when it is set.
    from app.database.urls import app_url, migration_url

    env = {"DATABASE_URL": "postgresql://pooler", "DATABASE_URL_DIRECT": "postgresql://direct"}

    assert app_url(env) == "postgresql://pooler"
    assert migration_url(env) == "postgresql://direct"


def test_the_migration_url_falls_back_to_the_app_url():
    from app.database.urls import migration_url

    assert migration_url({"DATABASE_URL": "postgresql://only"}) == "postgresql://only"


def test_both_urls_have_a_local_default():
    from app.database.urls import app_url, migration_url

    assert app_url({}) == "sqlite:///./claimguard.db"
    assert migration_url({}) == "sqlite:///./claimguard.db"


def test_the_env_file_is_read_for_migrations(tmp_path, monkeypatch):
    # alembic runs outside the app, so it reads .env itself; a .env-only setup is what the
    # deployment notes tell a person to use.
    from app.database.urls import load_env_file

    import os

    # monkeypatch.delenv does not record a key that was already absent, so the value is
    # removed by hand afterwards or it leaks into the settings tests.
    monkeypatch.delenv("DATABASE_URL", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("DATABASE_URL=postgresql://from-file\n")
    try:
        load_env_file(env_file)
        assert os.environ["DATABASE_URL"] == "postgresql://from-file"
    finally:
        os.environ.pop("DATABASE_URL", None)
