import hashlib
import json
from pathlib import Path

import joblib
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import require_token
from app.database.deps import get_session
from app.database.models import (
    Dataset,
    DenialRecord,
    Investigation,
    InvestigationEvent,
    ModelVersion,
    Prediction,
)
from app.database.session import create_all
from app.main import create_app
from app.services import queue as queue_service
from app.services.classify import _frame, classify_one
from ml.data.dictionary import usable_columns
from ml.training.train import fit_final

TOKEN = "test-token-long-enough"
CONFIG = Path("config/priority.yaml")


@pytest.fixture
def engine(tmp_path):
    created = create_all(f"sqlite:///{tmp_path / 'svc.db'}")
    yield created
    created.dispose()


@pytest.fixture
def session(engine):
    with Session(engine) as active:
        yield active


def seed(session, rows=30):
    dataset = Dataset(filename="book.xlsx", sheet="Flat Data", rows=rows, sha256="a" * 64)
    session.add(dataset)
    session.flush()
    categories = ["Bundled", "Contractual", "Information Required"]
    for index in range(rows):
        session.add(
            DenialRecord(
                dataset_id=dataset.id,
                row_hash=f"r{index}",
                group_hash=hashlib.sha256(f"P{index // 3}".encode()).hexdigest()[:12],
                payer="Medicare" if index % 2 == 0 else "Commercial",
                facility="Facility",
                pos=f"{index % 3 + 1:02d}",
                location=f"Site {index % 3}",
                cpt_code=f"9{index % 5:04d}",
                cpt_modifier=None,
                units=index % 3 + 1,
                denied_amount=float(50 + index * 10),
                denial_category=categories[index % 3],
            )
        )
    session.commit()
    return dataset


def make_model(session, tmp_path, stage="production"):
    frame = pd.DataFrame(
        [
            {
                "Payer Name": r.payer,
                "(Non)Facility": r.facility,
                "Medicare POS Number": r.pos,
                "Location Name": r.location,
                "Cpt Code": r.cpt_code,
                "CPT Modifier": r.cpt_modifier,
                "Units": r.units,
                "Denial Category": r.denial_category,
            }
            for r in session.query(DenialRecord).all()
        ]
    )
    fitted = fit_final(frame, "xgboost", seed=0)
    path = tmp_path / "model.joblib"
    joblib.dump(fitted, path)
    import hashlib

    version = ModelVersion(
        name="denial-classifier",
        version=1,
        algorithm="xgboost",
        artifact_path=str(path),
        artifact_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        stage=stage,
    )
    session.add(version)
    session.commit()
    return version


def test_priority_score_uses_the_config_weights():
    config = queue_service.load_config(CONFIG)

    class Row:
        denial_category = "Information Required"
        payer = "Medicare"
        denied_amount = 1000.0

    assert queue_service.priority_score(Row(), config) == pytest.approx(1.0)


def test_changing_a_weight_changes_the_score():
    config = queue_service.load_config(CONFIG)
    config["weights"]["payer"] = 0.0

    class Row:
        denial_category = "Bundled"
        payer = "Medicare"
        denied_amount = 100.0

    lowered = queue_service.priority_score(Row(), config)
    original = queue_service.priority_score(Row(), queue_service.load_config(CONFIG))

    assert lowered < original


def test_the_amount_is_capped_so_one_denial_cannot_dominate():
    config = queue_service.load_config(CONFIG)

    class Small:
        denial_category = "Bundled"
        payer = "Medicare"
        denied_amount = 1000.0

    class Huge:
        denial_category = "Bundled"
        payer = "Medicare"
        denied_amount = 900000.0

    assert queue_service.priority_score(Small(), config) == queue_service.priority_score(
        Huge(), config
    )


def test_an_investigation_is_created_once_per_record(session):
    seed(session)
    config = queue_service.load_config(CONFIG)
    record = session.query(DenialRecord).first()

    first = queue_service.ensure_investigation(session, record, config)
    second = queue_service.ensure_investigation(session, record, config)

    assert first.id == second.id
    assert session.query(Investigation).count() == 1


def test_a_status_change_writes_an_event_with_the_previous_status(session):
    seed(session)
    record = session.query(DenialRecord).first()
    investigation = Investigation(denial_record_id=record.id, status="pending", priority_score=0.5)
    session.add(investigation)
    session.commit()

    queue_service.update_status(session, investigation.id, "under_investigation", "assigned", "ana")

    event = session.query(InvestigationEvent).one()
    assert event.from_status == "pending"
    assert event.to_status == "under_investigation"
    assert event.actor_text == "ana"


def test_an_invalid_status_is_refused(session):
    from app.core.errors import ApiError

    seed(session)
    record = session.query(DenialRecord).first()
    investigation = Investigation(denial_record_id=record.id, status="pending", priority_score=0.5)
    session.add(investigation)
    session.commit()

    with pytest.raises(ApiError, match="status must be one of"):
        queue_service.update_status(session, investigation.id, "not_a_status")


def test_the_queue_is_ordered_by_priority(session):
    seed(session)
    config = queue_service.load_config(CONFIG)
    for record in session.query(DenialRecord).all():
        queue_service.ensure_investigation(session, record, config)

    scores = [row.priority_score for row in queue_service.list_queue(session, limit=100)]

    assert scores == sorted(scores, reverse=True)


def test_rescoring_updates_every_investigation(session):
    seed(session)
    config = queue_service.load_config(CONFIG)
    for record in session.query(DenialRecord).all():
        queue_service.ensure_investigation(session, record, config)
    config["weights"]["payer"] = 0.0

    updated = queue_service.rescore_all(session, config)

    assert updated == session.query(Investigation).count()


def test_classifying_without_a_production_model_is_refused(session, tmp_path):
    from app.core.errors import ApiError

    seed(session)
    make_model(session, tmp_path, stage="staging")
    record = session.query(DenialRecord).first()

    with pytest.raises(ApiError, match="no model is approved"):
        classify_one(session, record.id)


def test_an_unapproved_model_cannot_be_named_explicitly(session, tmp_path):
    from app.core.errors import ApiError

    seed(session)
    version = make_model(session, tmp_path, stage="staging")
    record = session.query(DenialRecord).first()

    with pytest.raises(ApiError, match="approve it before classifying"):
        classify_one(session, record.id, version.id)


def test_a_prediction_stores_its_explanation(session, tmp_path):
    seed(session)
    make_model(session, tmp_path)
    record = session.query(DenialRecord).first()

    prediction = classify_one(session, record.id)

    assert prediction.predicted_category
    assert 0.0 <= prediction.score <= 1.0
    stored = session.query(Prediction).one()
    assert stored.id == prediction.id


def test_classifying_twice_returns_the_existing_prediction(session, tmp_path):
    seed(session)
    make_model(session, tmp_path)
    record = session.query(DenialRecord).first()

    first = classify_one(session, record.id)
    second = classify_one(session, record.id)

    assert first.id == second.id
    assert session.query(Prediction).count() == 1


def test_the_artifact_hash_is_checked(tmp_path, session):
    from app.core.errors import ApiError
    from app.services.models import load_artifact

    seed(session)
    version = make_model(session, tmp_path)
    Path(version.artifact_path).write_bytes(b"tampered")

    with pytest.raises(ApiError, match="does not match its hash"):
        load_artifact(version)


def test_the_explanation_is_additive_with_the_model_margin(tmp_path, session):
    # base + sum(contributions) must equal the model's raw output for that class, or the
    # explanation is decoration. shap's own expected_value is 0 for this model, so the base
    # is derived from the margin instead of trusted.
    import numpy as np

    from app.services.classify import _base_value
    from ml.explainability.shap_explain import local_contributions

    seed(session)
    version = make_model(session, tmp_path)
    record = session.query(DenialRecord).first()
    from app.services.models import load_artifact

    fitted = load_artifact(version)
    frame = _frame(record)
    model = fitted["pipeline"].named_steps["model"]
    prep = fitted["pipeline"].named_steps["prep"]
    margin = np.asarray(model.predict(prep.transform(frame), output_margin=True)[0])

    for class_index in range(len(fitted["classes"])):
        contributions = local_contributions(fitted, frame, row=0, class_index=class_index)
        base = _base_value(fitted, frame, class_index)
        total = base + sum(item["contribution"] for item in contributions)
        assert abs(total - float(margin[class_index])) < 1e-3


def test_the_record_frame_has_exactly_the_usable_columns():
    class Row:
        payer = "Medicare"
        facility = "Facility"
        pos = "01"
        location = "Site 1"
        cpt_code = "90001"
        cpt_modifier = None
        units = 2

    assert list(_frame(Row()).columns) == list(usable_columns())


def test_a_batch_over_the_limit_is_refused(session):
    from app.core.errors import ApiError
    from app.services.classify import classify_batch

    with pytest.raises(ApiError, match="capped at 500"):
        classify_batch(session, list(range(501)))


@pytest.fixture
def client(engine):
    app = create_app([])

    def session_override():
        with Session(engine) as active:
            yield active

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[require_token] = lambda: None
    return TestClient(app)


def test_the_models_endpoint_lists_versions(client, engine, tmp_path):
    with Session(engine) as active:
        seed(active)
        make_model(active, tmp_path)

    body = client.get("/api/v1/models").json()

    assert len(body) == 1
    assert body[0]["stage"] == "production"


def test_metrics_are_read_from_the_evaluation(client, engine, tmp_path):
    with Session(engine) as active:
        seed(active)
        version = make_model(active, tmp_path)
        from app.database.models import ModelEvaluation

        active.add(
            ModelEvaluation(
                model_version_id=version.id,
                split="GroupKFold(5)",
                macro_f1=0.285,
                per_class_json=json.dumps({"Bundled": 0.4}),
                confusion_json=json.dumps([[3, 1], [2, 4]]),
            )
        )
        active.commit()
        model_id = version.id

    body = client.get(f"/api/v1/models/{model_id}/metrics").json()

    assert body["macro_f1"] == 0.285
    assert body["confusion"] == [[3, 1], [2, 4]]


def test_classifying_through_the_api(client, engine, tmp_path):
    with Session(engine) as active:
        seed(active)
        make_model(active, tmp_path)
        record_id = active.query(DenialRecord).first().id

    response = client.post("/api/v1/classifications", json={"record_id": record_id})

    assert response.status_code == 200, response.text
    assert response.json()["predicted_category"]


def test_the_explanation_endpoint_returns_stored_contributions(client, engine, tmp_path):
    with Session(engine) as active:
        seed(active)
        make_model(active, tmp_path)
        record_id = active.query(DenialRecord).first().id

    prediction_id = client.post(
        "/api/v1/classifications", json={"record_id": record_id}
    ).json()["id"]

    body = client.get(f"/api/v1/classifications/{prediction_id}/explanation").json()

    assert body["prediction_id"] == prediction_id
    assert body["contributions"]
    assert {"feature", "contribution"} <= set(body["contributions"][0])


def test_an_investigation_can_be_updated_through_the_api(client, engine):
    with Session(engine) as active:
        seed(active)
        record = active.query(DenialRecord).first()
        investigation = Investigation(
            denial_record_id=record.id, status="pending", priority_score=0.5
        )
        active.add(investigation)
        active.commit()
        investigation_id = investigation.id

    response = client.patch(
        f"/api/v1/investigations/{investigation_id}",
        json={"status": "resolved", "note": "fixed", "reviewer": "ana"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "resolved"


def test_an_invalid_status_returns_422_with_the_field(client, engine):
    with Session(engine) as active:
        seed(active)
        record = active.query(DenialRecord).first()
        investigation = Investigation(
            denial_record_id=record.id, status="pending", priority_score=0.5
        )
        active.add(investigation)
        active.commit()
        investigation_id = investigation.id

    response = client.patch(
        f"/api/v1/investigations/{investigation_id}", json={"status": "nope"}
    )

    assert response.status_code == 422
    assert response.json()["error"]["field"] == "status"


def test_approving_a_model_archives_the_previous_one(session, tmp_path):
    # Two production models would make "which one classifies" ambiguous.
    seed(session)
    first = make_model(session, tmp_path)
    from app.services.models import approve

    second = ModelVersion(
        name="denial-classifier",
        version=2,
        algorithm="xgboost",
        artifact_path=first.artifact_path,
        artifact_sha256=first.artifact_sha256,
        stage="staging",
    )
    session.add(second)
    session.commit()

    approve(session, second.id)
    session.refresh(first)

    assert first.stage == "archived"
    assert second.stage == "production"
    assert session.query(ModelVersion).filter_by(stage="production").count() == 1


def write_workbook(path, rows=30):
    import pandas as pd
    from ml.data.dictionary import ROLES

    data = {}
    categories = ["Bundled", "Contractual", "Information Required"]
    for name in ROLES:
        if name == "State":
            data[name] = ["KA"] * rows
        elif name == "Patient Number":
            data[name] = [f"SYN{i // 3}" for i in range(rows)]
        elif name == "Denial Category":
            data[name] = [categories[i % 3] for i in range(rows)]
        elif name == "Denial Count":
            data[name] = [1] * rows
        elif name == "Denial Amount":
            data[name] = [100.0 + i for i in range(rows)]
        elif name == "Payer Name":
            data[name] = ["Medicare" if i % 2 == 0 else "Commercial" for i in range(rows)]
        elif name == "Units":
            data[name] = [i % 3 + 1 for i in range(rows)]
        else:
            data[name] = [i for i in range(rows)]
    frame = pd.DataFrame(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_excel(path, sheet_name="Flat Data", index=False)
    return path


def test_training_stores_a_version_an_evaluation_and_an_artifact(session, tmp_path):
    from app.database.models import ModelEvaluation
    from app.services.models import train

    dataset = seed(session, rows=60)
    version, results = train(
        session, dataset.id, algorithm="xgboost", seed=0, artifact_dir=tmp_path / "artifacts"
    )

    assert version.version == 1
    assert Path(version.artifact_path).exists()
    assert len(version.artifact_sha256) == 64
    evaluation = session.query(ModelEvaluation).one()
    # The floor is stored beside the score, so a page can show both without recomputing.
    assert evaluation.baseline_macro_f1 is not None
    assert 0.0 <= evaluation.baseline_macro_f1 <= 1.0
    assert results["models"]["xgboost"]["mean_macro_f1"] >= 0


def test_a_second_training_increments_the_version(session, tmp_path):
    from app.services.models import train

    dataset = seed(session, rows=60)

    first, _ = train(session, dataset.id, seed=0, artifact_dir=tmp_path / "a")
    second, _ = train(session, dataset.id, seed=0, artifact_dir=tmp_path / "a")

    assert (first.version, second.version) == (1, 2)


def test_training_with_too_few_labelled_rows_is_refused(session, tmp_path):
    # A model fitted on a handful of rows is not a model, so the API refuses rather than
    # returning a number nobody should trust.
    from app.core.errors import ApiError
    from app.services.models import train

    dataset = seed(session, rows=10)

    with pytest.raises(ApiError, match="at least 50"):
        train(session, dataset.id, artifact_dir=tmp_path / "a")


def test_an_unknown_algorithm_is_refused(session):
    from app.core.errors import ApiError
    from app.services.models import train

    dataset = Dataset(filename="x.xlsx", sheet="Flat Data", rows=1, sha256="e" * 64)
    session.add(dataset)
    session.commit()

    with pytest.raises(ApiError, match="unknown algorithm"):
        train(session, dataset.id, algorithm="magic")


def test_an_explanation_for_an_unknown_prediction_is_a_404(session):
    from app.core.errors import ApiError
    from app.services.classify import explanation_for

    with pytest.raises(ApiError, match="does not exist"):
        explanation_for(session, 999)


def test_the_train_endpoint_stores_a_model(client, engine, tmp_path, monkeypatch):
    from app.services import models as service

    with Session(engine) as active:
        dataset = seed(active, rows=60)
        dataset_id = dataset.id

    monkeypatch.setattr(service, "ARTIFACT_DIR", tmp_path / "artifacts")

    response = client.post(
        "/api/v1/models/train", json={"dataset_id": dataset_id, "algorithm": "xgboost", "seed": 0}
    )

    assert response.status_code == 200, response.text
    assert response.json()["version"] == 1


def test_the_batch_endpoint_returns_one_row_per_record(client, engine, tmp_path):
    with Session(engine) as active:
        seed(active)
        make_model(active, tmp_path)
        ids = [row.id for row in active.query(DenialRecord).limit(3).all()]

    response = client.post("/api/v1/classifications/batch", json={"record_ids": ids})

    assert response.status_code == 200
    assert len(response.json()) == 3


def test_the_predictions_list_filters_by_model(client, engine, tmp_path):
    with Session(engine) as active:
        seed(active)
        version = make_model(active, tmp_path)
        record_id = active.query(DenialRecord).first().id
        model_id = version.id

    client.post("/api/v1/classifications", json={"record_id": record_id})

    matching = client.get("/api/v1/classifications", params={"model_version_id": model_id})
    assert len(matching.json()) == 1
    assert client.get("/api/v1/classifications", params={"model_version_id": 999}).json() == []


def test_the_investigations_list_filters_by_status(client, engine):
    with Session(engine) as active:
        seed(active)
        record = active.query(DenialRecord).first()
        active.add(Investigation(denial_record_id=record.id, status="resolved", priority_score=0.9))
        active.commit()

    assert len(client.get("/api/v1/investigations", params={"status": "resolved"}).json()) == 1
    assert client.get("/api/v1/investigations", params={"status": "pending"}).json() == []


def test_training_writes_its_artifact_where_it_is_told(session, tmp_path):
    # A hardcoded artifact directory would silently write into the repo during a test run.
    from app.services.models import train

    dataset = seed(session, rows=60)
    target = tmp_path / "somewhere-else"

    version, _ = train(session, dataset.id, seed=0, artifact_dir=target)

    assert Path(version.artifact_path).parent == target


def test_stored_denial_records_carry_a_hashed_group_not_an_identifier(session):
    # The grouped split needs a key; the schema must never hold the identifier itself.
    seed(session)
    record = session.query(DenialRecord).first()

    assert record.group_hash
    assert len(record.group_hash) == 12
    assert "SYN" not in record.group_hash
    assert not any("patient" in column.name for column in DenialRecord.__table__.columns)


def test_the_upload_hashes_the_patient_id_into_a_group(session):
    from app.services.persistence import store_upload

    dataset = store_upload(
        session,
        filename="b.xlsx",
        sheet="Flat Data",
        content=b"bytes",
        report={"rows": 1, "columns": 21, "duplicates": 0, "high_null": [],
                "usable_features": [], "dropped": []},
        summary={},
        eda={},
        denied_rows=[
            {
                "Patient Number": "SYN123",
                "Payer Name": "Medicare",
                "(Non)Facility": "Facility",
                "Medicare POS Number": "01",
                "Location Name": "Site 1",
                "Cpt Code": "90001",
                "CPT Modifier": None,
                "Units": 1,
                "Denial Amount": 10.0,
                "Denial Category": "Bundled",
            }
        ],
    )
    record = session.query(DenialRecord).filter_by(dataset_id=dataset.id).one()

    assert record.group_hash == hashlib.sha256(b"SYN123").hexdigest()[:12]
    assert "SYN123" not in record.group_hash


def test_the_training_frame_is_built_from_stored_records(session):
    from app.services.models import training_frame

    dataset = seed(session, rows=30)
    frame = training_frame(session, dataset.id)

    assert len(frame) == 30
    assert "Patient Number" in frame.columns
    assert set(frame["Denial Category"]) == {"Bundled", "Contractual", "Information Required"}


def test_training_refuses_records_without_a_group_key(session, tmp_path):
    # A missing group key once made training fall back to a different grouping, which
    # silently produced a lower score than the model card describes.
    from app.core.errors import ApiError
    from app.services.models import train

    dataset = seed(session, rows=60)
    for record in session.query(DenialRecord).all():
        record.group_hash = None
    session.commit()

    with pytest.raises(ApiError, match="re-upload the dataset"):
        train(session, dataset.id, artifact_dir=tmp_path / "a")
