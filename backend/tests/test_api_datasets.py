import io
from functools import lru_cache

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.core.security import require_token
from app.database.deps import get_session
from app.database.models import Base, Dataset, DenialRecord
from app.database.session import create_all
from app.main import create_app
from ml.data.dictionary import ROLES

COLUMNS = list(ROLES)
TOKEN = "test-token-long-enough"


@lru_cache(maxsize=8)
def workbook_bytes(rows=8, drop=None):
    # Cached: an xlsx carries creation timestamps, so building it twice yields different
    # bytes and the duplicate-detection tests would fail at random.
    data = {}
    for name in COLUMNS:
        if name == drop:
            continue
        if name == "State":
            data[name] = ["KA"] * rows
        elif name == "Patient Number":
            data[name] = [f"SYN{i}" for i in range(rows)]
        elif name == "Denial Category":
            data[name] = ["Bundled" if i % 2 == 0 else None for i in range(rows)]
        elif name == "Denial Count":
            data[name] = [1 if i % 2 == 0 else 0 for i in range(rows)]
        elif name == "Denial Amount":
            data[name] = [120.0 if i % 2 == 0 else 0.0 for i in range(rows)]
        elif name == "Payer Name":
            data[name] = ["Medicare" if i % 2 == 0 else "Commercial" for i in range(rows)]
        else:
            data[name] = [i for i in range(rows)]
    buffer = io.BytesIO()
    pd.DataFrame(data).to_excel(buffer, sheet_name="Flat Data", index=False)
    return buffer.getvalue()


@pytest.fixture
def engine(tmp_path):
    created = create_all(f"sqlite:///{tmp_path / 'api.db'}")
    yield created
    created.dispose()


@pytest.fixture
def client(engine):
    app = create_app(["http://localhost:8501"])

    def session_override():
        with Session(engine) as session:
            yield session

    def token_override():
        return None

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[require_token] = token_override
    return TestClient(app)


def upload(client, content=None, filename="book.xlsx", sheet="Flat Data"):
    # `content or ...` would turn an empty upload into the default workbook, which is exactly
    # the case one of these tests exists to check.
    payload = workbook_bytes() if content is None else content
    return client.post(
        "/api/v1/datasets/upload",
        files={"file": (filename, payload, "application/vnd.ms-excel")},
        params={"sheet": sheet},
    )


def test_health_is_public(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_an_upload_is_stored_with_its_records(client, engine):
    response = upload(client)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["rows"] == 8
    assert len(body["sha256"]) == 64

    with Session(engine) as session:
        assert session.query(Dataset).count() == 1
        assert session.query(DenialRecord).count() == 4


def test_the_same_file_twice_is_refused(client):
    upload(client)
    second = upload(client)

    assert second.status_code == 409
    assert second.json()["error"]["code"] == "duplicate_upload"


def test_a_bad_file_returns_the_error_shape(client):
    response = upload(client, content=workbook_bytes(drop="Units"))

    assert response.status_code == 422
    body = response.json()["error"]
    assert body["code"] == "invalid_dataset"
    assert "Units" in body["message"]


def test_an_upload_over_the_size_cap_is_refused(client, monkeypatch):
    # 50 MB is too slow to actually upload, so the limit is lowered for the test.
    monkeypatch.setattr("app.api.datasets.MAX_UPLOAD_BYTES", 10)

    response = upload(client)

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "file_too_large"


def test_an_empty_upload_is_refused(client):
    response = upload(client, content=b"")

    assert response.status_code == 422


def test_the_quality_report_is_read_back_not_recomputed(client):
    dataset_id = upload(client).json()["id"]

    body = client.get(f"/api/v1/datasets/{dataset_id}/quality").json()

    assert body["rows"] == 8
    assert body["columns"] == len(COLUMNS)
    assert body["usable_features"] != []
    assert "Patient Number" in body["dropped"]


def test_an_unknown_dataset_is_a_404_with_the_error_shape(client):
    response = client.get("/api/v1/datasets/999/quality")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_the_overview_reports_both_denial_definitions(client):
    dataset_id = upload(client).json()["id"]

    body = client.get("/api/v1/analytics/overview", params={"dataset_id": dataset_id}).json()

    assert body["rows"] == 8
    assert body["denied"] == 4
    assert body["denied_with_amount"] == 4
    assert body["rate"] == 0.5


def test_the_denials_endpoint_switches_on_dimension(client):
    dataset_id = upload(client).json()["id"]

    payers = client.get(
        "/api/v1/analytics/denials", params={"dataset_id": dataset_id, "dimension": "payer"}
    ).json()
    locations = client.get(
        "/api/v1/analytics/denials", params={"dataset_id": dataset_id, "dimension": "location"}
    ).json()

    assert payers["dimension"] == "payer"
    assert {item["value"] for item in payers["items"]} == {"Medicare", "Commercial"}
    assert locations["dimension"] == "location"


def test_an_unknown_dimension_is_refused_with_the_field_named(client):
    dataset_id = upload(client).json()["id"]

    response = client.get(
        "/api/v1/analytics/denials", params={"dataset_id": dataset_id, "dimension": "nope"}
    )

    assert response.status_code == 422
    assert response.json()["error"]["field"] == "dimension"


def test_a_denial_record_can_be_read_back(client):
    upload(client)

    body = client.get("/api/v1/denial-records/1").json()

    assert body["payer"] in {"Medicare", "Commercial"}
    assert body["denial_category"] == "Bundled"


def test_an_unknown_record_is_a_404(client):
    assert client.get("/api/v1/denial-records/999").status_code == 404


def test_stored_records_carry_no_patient_value(client, engine):
    upload(client)

    with Session(engine) as session:
        record = session.query(DenialRecord).first()
        dumped = {c.name for c in DenialRecord.__table__.columns}

    assert "patient" not in " ".join(dumped).lower()
    assert record.row_hash != "SYN0"


def test_datasets_paginate(client):
    upload(client)

    body = client.get("/api/v1/datasets", params={"limit": 1, "offset": 0}).json()

    assert body["limit"] == 1
    assert body["total"] == 1
    assert len(body["items"]) == 1


def test_the_page_size_is_capped(client):
    response = client.get("/api/v1/datasets", params={"limit": 501})
    assert response.status_code == 422


def test_the_token_is_required_on_upload(monkeypatch):
    # No override here, so the real dependency runs and must reject the request.
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost:5432/x")
    monkeypatch.setenv("API_TOKEN", TOKEN)
    monkeypatch.setenv("CORS_ORIGINS", '["http://localhost:8501"]')
    from app.core.settings import get_settings

    get_settings.cache_clear()
    client = TestClient(create_app([]))

    response = client.post("/api/v1/datasets/upload", files={"file": ("b.xlsx", b"x")})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"
    get_settings.cache_clear()


def test_a_wrong_token_is_rejected(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost:5432/x")
    monkeypatch.setenv("API_TOKEN", TOKEN)
    monkeypatch.setenv("CORS_ORIGINS", '["http://localhost:8501"]')
    from app.core.settings import get_settings

    get_settings.cache_clear()
    app = create_app([])
    client = TestClient(app)

    response = client.post(
        "/api/v1/datasets/upload",
        files={"file": ("b.xlsx", b"x")},
        headers={"Authorization": "Bearer wrong-token"},
    )

    assert response.status_code == 401
    get_settings.cache_clear()


def test_an_api_error_renders_the_contract():
    error = ApiError(409, "duplicate_upload", "already here")

    assert error.status == 409
    assert error.code == "duplicate_upload"
    assert Base.metadata.tables


def test_a_dataset_without_a_quality_report_is_a_404(client, engine):
    # Can only happen if a row was written outside the upload path, but the API must not
    # return a half-built response when it does.
    from app.database.models import Dataset
    from sqlalchemy.orm import Session

    with Session(engine) as session:
        session.add(Dataset(filename="orphan.xlsx", sheet="Flat Data", rows=1, sha256="f" * 64))
        session.commit()

    response = client.get("/api/v1/datasets/1/quality")

    assert response.status_code == 404
    assert "no quality report" in response.json()["error"]["message"]


def test_a_stale_upload_can_be_replaced(client, engine):
    # Records written before the group key existed cannot be repaired, so the same file must
    # be re-uploadable rather than blocked as a duplicate.
    from sqlalchemy.orm import Session

    from app.database.models import DenialRecord

    upload(client)
    with Session(engine) as session:
        for record in session.query(DenialRecord).all():
            record.group_hash = None
        session.commit()

    second = upload(client)

    assert second.status_code == 200, second.text
    with Session(engine) as session:
        records = session.query(DenialRecord).all()
        assert records
        assert all(record.group_hash for record in records)


def test_a_fresh_upload_is_still_a_duplicate(client):
    upload(client)

    second = upload(client)

    assert second.status_code == 409


def test_a_dataset_with_predictions_is_not_replaced(client, engine):
    from sqlalchemy.orm import Session

    from app.database.models import DenialRecord, ModelVersion, Prediction

    upload(client)
    with Session(engine) as session:
        for record in session.query(DenialRecord).all():
            record.group_hash = None
        version = ModelVersion(
            name="m",
            version=1,
            algorithm="xgboost",
            artifact_path="a",
            artifact_sha256="b",
            stage="production",
        )
        session.add(version)
        session.flush()
        record = session.query(DenialRecord).first()
        session.add(
            Prediction(
                model_version_id=version.id,
                denial_record_id=record.id,
                predicted_category="Bundled",
                score=0.5,
            )
        )
        session.commit()

    second = upload(client)

    assert second.status_code == 409
    assert "predictions" in second.json()["error"]["message"]


def test_the_records_endpoint_lists_real_ids(client):
    # The UI needs ids it can show; typing a primary key failed three times in integration.
    upload(client)

    rows = client.get("/api/v1/datasets/1/records").json()

    assert rows
    assert {"id", "payer", "cpt_code", "denial_category"} <= set(rows[0])


def test_every_dimension_returns_one_shape(client):
    dataset_id = upload(client).json()["id"]

    shapes = {}
    for dimension in ("payer", "location", "pos", "category"):
        body = client.get(
            "/api/v1/analytics/denials", params={"dataset_id": dataset_id, "dimension": dimension}
        ).json()
        shapes[dimension] = set(body["items"][0]) if body["items"] else set()
        assert body["measure"]

    assert len({frozenset(value) for value in shapes.values()}) == 1
    assert shapes["payer"] == {"value", "count", "rate"}


def test_the_records_endpoint_returns_ids_in_order(client):
    upload(client)

    ids = [row["id"] for row in client.get("/api/v1/datasets/1/records").json()]

    assert ids == sorted(ids)


def test_a_dimension_count_matches_its_denials(client):
    dataset_id = upload(client).json()["id"]

    body = client.get(
        "/api/v1/analytics/denials", params={"dataset_id": dataset_id, "dimension": "payer"}
    ).json()

    total = sum(item["count"] for item in body["items"])
    assert total == client.get(
        "/api/v1/analytics/overview", params={"dataset_id": dataset_id}
    ).json()["denied"]


def test_records_are_ordered_even_when_inserted_out_of_order(client, engine):
    # Insertion order is not id order once rows are written explicitly, and the picker reads
    # better sorted.
    from sqlalchemy.orm import Session

    from app.database.models import Dataset, DenialRecord

    with Session(engine) as session:
        dataset = Dataset(filename="b.xlsx", sheet="Flat Data", rows=2, sha256="c" * 64)
        session.add(dataset)
        session.flush()
        for identifier in (9, 3):
            session.add(
                DenialRecord(
                    id=identifier,
                    dataset_id=dataset.id,
                    row_hash=f"r{identifier}",
                    payer="Medicare",
                    facility="Facility",
                    pos="01",
                    location="Site 1",
                    cpt_code="90001",
                    units=1,
                    denied_amount=1.0,
                    denial_category="Bundled",
                )
            )
        session.commit()
        dataset_id = dataset.id

    ids = [row["id"] for row in client.get(f"/api/v1/datasets/{dataset_id}/records").json()]

    assert ids == [3, 9]


def test_a_corrupt_workbook_is_a_422_not_a_500(client):
    # A file named .xlsx that pandas cannot parse must be refused, not crash the handler.
    response = upload(client, content=b"not a workbook")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_dataset"


def test_an_unknown_sheet_is_named_in_the_error(client):
    response = upload(client, sheet="No Such Sheet")

    assert response.status_code == 422
    assert "No Such Sheet" in response.json()["error"]["message"]


def test_a_filename_longer_than_the_column_is_refused(client):
    response = upload(client, filename="x" * 300 + ".xlsx")

    assert response.status_code == 422
    assert "255" in response.json()["error"]["message"]


def test_a_sheet_name_longer_than_the_column_is_refused(client):
    response = upload(client, sheet="s" * 200)

    assert response.status_code == 422
    assert "120" in response.json()["error"]["message"]


def test_an_unknown_field_in_a_request_body_is_refused(client):
    # A typo in a client payload should be a 422, not silently ignored.
    response = client.patch("/api/v1/investigations/1", json={"status": "resolved", "bogus": 1})

    assert response.status_code == 422


def test_a_re_upload_refills_a_queue_that_was_never_filled(client, engine):
    # A dataset written by a build before the queue was wired has records and no
    # investigations; re-uploading the same file must repair it, not answer 409 forever.
    from sqlalchemy.orm import Session

    from app.database.models import Investigation

    upload(client)
    with Session(engine) as session:
        session.query(Investigation).delete()
        session.commit()

    second = upload(client)

    assert second.status_code == 200
    with Session(engine) as session:
        assert session.query(Investigation).count() == 4


def test_a_re_upload_replaces_records_that_hold_the_nan_modifier(client, engine):
    from sqlalchemy.orm import Session

    from app.database.models import Dataset, DenialRecord

    upload(client)
    with Session(engine) as session:
        for record in session.query(DenialRecord).all():
            record.cpt_modifier = "nan"
        session.commit()

    second = upload(client)

    assert second.status_code == 200
    with Session(engine) as session:
        assert session.query(Dataset).count() == 1
        assert session.query(DenialRecord).filter_by(cpt_modifier="nan").count() == 0
