import io
import logging

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.logging import RedactionFilter
from app.core.security import require_token
from app.database.deps import get_session
from app.database.models import DenialRecord, Investigation, InvestigationEvent
from app.database.session import create_all
from app.main import create_app
from app.services import queue
from ml.data.dictionary import ROLES

COLUMNS = list(ROLES)


def workbook_bytes(rows=8):
    # Same shape as the API tests: every other row is a denial.
    data = {}
    for name in COLUMNS:
        if name == "State":
            data[name] = ["KA"] * rows
        elif name == "Patient Number":
            data[name] = [f"SYN{i}" for i in range(rows)]
        elif name == "Denial Category":
            # Three categories, not one: a single-class label set cannot be trained on.
            labels = ["Bundled", "Contractual", "Information Required"]
            data[name] = [labels[i % 3] if i % 2 == 0 else None for i in range(3 * rows)][:rows]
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
    created = create_all(f"sqlite:///{tmp_path / 'wiring.db'}")
    yield created
    created.dispose()


@pytest.fixture
def client(engine):
    app = create_app(["http://localhost:8501"])

    def session_override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[require_token] = lambda: None
    return TestClient(app)


def upload(client, rows=8):
    return client.post(
        "/api/v1/datasets/upload",
        files={"file": ("book.xlsx", workbook_bytes(rows), "application/vnd.ms-excel")},
    )


def test_upload_fills_the_queue_with_one_entry_per_denial(client, engine):
    assert upload(client).status_code == 200

    with Session(engine) as session:
        denials = session.query(DenialRecord).count()
        investigations = session.query(Investigation).count()

    assert denials == 4
    assert investigations == denials


def test_a_queued_investigation_can_be_updated_and_keeps_a_trail(client, engine):
    upload(client)
    queued = client.get("/api/v1/investigations").json()

    response = client.patch(
        f"/api/v1/investigations/{queued[0]['id']}",
        json={"status": "resolved", "note": "called the payer", "reviewer": "analyst"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "resolved"
    with Session(engine) as session:
        event = session.query(InvestigationEvent).one()
        assert (event.from_status, event.to_status) == ("pending", "resolved")


def test_the_queue_score_comes_from_the_priority_config(client, engine):
    upload(client)

    with Session(engine) as session:
        record = session.query(DenialRecord).first()
        stored = session.query(Investigation).first()
        expected = queue.priority_score(record, queue.load_config())

    assert stored.priority_score == expected


def test_the_queue_is_ordered_by_score(client):
    upload(client)

    scores = [row["priority_score"] for row in client.get("/api/v1/investigations").json()]

    assert scores == sorted(scores, reverse=True)


def test_the_sixth_write_in_a_minute_is_refused(client):
    for rows in (4, 6, 8, 10, 12):
        assert upload(client, rows=rows).status_code == 200

    refused = upload(client, rows=14)

    assert refused.status_code == 429
    assert refused.json()["error"]["code"] == "rate_limited"


def test_startup_installs_the_redaction_filter(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost:5432/x")
    monkeypatch.setenv("API_TOKEN", "test-token-long-enough")
    monkeypatch.setenv("CORS_ORIGINS", '["http://localhost:8501"]')

    with TestClient(create_app([])):
        filters = [
            f for handler in logging.getLogger().handlers for f in handler.filters
        ]

    assert any(isinstance(item, RedactionFilter) for item in filters)


def test_startup_refuses_a_short_token(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost:5432/x")
    monkeypatch.setenv("API_TOKEN", "short")
    monkeypatch.setenv("CORS_ORIGINS", '["http://localhost:8501"]')

    with pytest.raises(Exception, match="api_token"):
        with TestClient(create_app([])):
            pass


def test_the_stored_score_does_not_follow_a_later_config_change(client, engine):
    # The caption says the weights apply at upload. Nothing rescores existing rows, so this
    # pins the behaviour the page describes rather than the one a reader might assume.
    upload(client)

    with Session(engine) as session:
        stored = session.query(Investigation).first().priority_score
        config = queue.load_config()
        config["weights"]["payer"] = 0.9
        record = session.query(DenialRecord).first()
        rescored = queue.priority_score(record, config)

    assert rescored != stored
    with Session(engine) as session:
        assert session.query(Investigation).first().priority_score == stored


def test_training_shares_the_same_write_budget(client):
    # 120 rows gives 60 labelled denials, past the 50 the trainer needs.
    dataset_id = upload(client, rows=120).json()["id"]
    payload = {"dataset_id": dataset_id}
    statuses = [client.post("/api/v1/models/train", json=payload).status_code for _ in range(4)]

    # One upload plus four trains is the whole budget; the next write is refused.
    assert statuses == [200] * 4
    assert client.post("/api/v1/models/train", json=payload).status_code == 429


def test_the_limiter_cannot_be_bypassed_with_extra_whitespace():
    # require_token strips the header, so "Bearer  <token>" is accepted; if the limiter keyed
    # on the raw header it would be a fresh bucket and the limit would mean nothing.
    from app.core.errors import ApiError
    from app.core.security import rate_limit, write_limiter

    write_limiter.reset()
    for _ in range(5):
        rate_limit("Bearer token-one")

    with pytest.raises(ApiError) as raised:
        rate_limit("Bearer  token-one")

    assert raised.value.status == 429


def _cors_origins(app):
    return [
        m.kwargs.get("allow_origins")
        for m in app.user_middleware
        if m.cls.__name__ == "CORSMiddleware"
    ]


def test_the_served_app_takes_its_origins_from_the_environment(monkeypatch):
    # create_app() with no argument is what uvicorn serves; CORS_ORIGINS has to reach it.
    monkeypatch.setenv("CORS_ORIGINS", '["https://demo.example"]')

    origins = _cors_origins(create_app())

    assert origins == [["https://demo.example"]]


def test_an_unparseable_cors_list_does_not_break_the_import(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "not json")

    assert _cors_origins(create_app()) == [[]]


def test_installing_the_filter_twice_adds_it_once():
    import logging as logging_module

    from app.core.logging import RedactionFilter, install

    handler = logging_module.StreamHandler()
    logger = logging_module.Logger("wiring-test", level=logging_module.INFO)
    logger.addHandler(handler)

    install(logger)
    install(logger)

    assert len([f for f in handler.filters if isinstance(f, RedactionFilter)]) == 1


def test_the_priority_config_loads_from_any_working_directory(monkeypatch, tmp_path):
    # The upload path reads the config, so a relative path would turn a server started
    # elsewhere into a 500 on the first upload.
    monkeypatch.chdir(tmp_path)

    assert queue.load_config()["weights"]


def test_a_500_keeps_the_cors_header(client):
    # A browser client must see the error body, not a network failure: the catch-all sits
    # inside the CORS layer for that reason.
    app = create_app(["https://demo.example"])

    @app.get("/boom")
    def boom():
        raise RuntimeError("kaboom")

    failing = TestClient(app, raise_server_exceptions=False)
    response = failing.get("/boom", headers={"Origin": "https://demo.example"})

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert response.headers["access-control-allow-origin"] == "https://demo.example"


def test_a_status_change_counts_against_the_write_budget(client):
    for _ in range(5):
        refused = client.patch("/api/v1/investigations/999", json={"status": "resolved"})
        assert refused.status_code == 404

    refused = client.patch("/api/v1/investigations/999", json={"status": "resolved"})

    assert refused.status_code == 429


def test_an_artifact_loads_from_another_working_directory(monkeypatch, tmp_path):
    # The stored path is relative to the repository; a server started elsewhere must still
    # find it, or every classification after a restart is a 409.
    import hashlib

    import joblib

    from app.database.models import ModelVersion
    from app.services import models as models_service

    path = models_service.ARTIFACT_DIR / "wiring-test.joblib"
    path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump({"fitted": True}, path)
    version = ModelVersion(
        name="wiring", version=1, algorithm="xgboost",
        artifact_path="ml/artifacts/wiring-test.joblib",
        artifact_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
    )
    try:
        monkeypatch.chdir(tmp_path)
        assert models_service.load_artifact(version) == {"fitted": True}
    finally:
        path.unlink()


def test_training_on_one_class_is_refused_with_a_reason(client):
    rows = []
    for i in range(120):
        rows.append({
            "State": "KA", "Patient Number": f"SYN{i}",
            "Denial Category": "Bundled" if i % 2 == 0 else "",
            "Denial Count": 1 if i % 2 == 0 else 0,
            "Denial Amount": 120.0 if i % 2 == 0 else 0.0,
            "Payer Name": "Medicare" if i % 2 == 0 else "Commercial", "Units": 1,
            **{name: f"v{i}" for name in COLUMNS if name not in {
                "State", "Patient Number", "Denial Category", "Denial Count",
                "Denial Amount", "Payer Name", "Units"}},
        })
    buffer = io.StringIO()
    pd.DataFrame(rows).to_csv(buffer, index=False)
    upload = client.post(
        "/api/v1/datasets/upload",
        files={"file": ("one.csv", buffer.getvalue().encode(), "text/csv")},
    )
    dataset_id = upload.json()["id"]

    response = client.post("/api/v1/models/train", json={"dataset_id": dataset_id})

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "one_class_only"


def test_a_blank_cell_is_stored_as_null_not_the_word_nan():
    # pandas gives NaN for a blank, and str(NaN) is "nan": 1,646 of 2,263 modifiers were
    # stored as the word before this was fixed.
    from app.services.persistence import _text

    assert _text(float("nan")) is None
    assert _text(None) is None
    assert _text("   ") is None
    assert _text("26") == "26"


def test_an_upload_with_a_blank_modifier_stores_null(client, engine):
    from app.database.models import DenialRecord

    rows = []
    for i in range(4):
        rows.append({
            "State": "KA", "Patient Number": f"SYN{i}",
            "Denial Category": "Bundled" if i % 2 == 0 else "",
            "Denial Count": 1 if i % 2 == 0 else 0,
            "Denial Amount": 120.0 if i % 2 == 0 else 0.0,
            "Payer Name": "Medicare" if i % 2 == 0 else "Commercial",
            "Units": 1, "CPT Modifier": "",
            **{name: f"v{i}" for name in COLUMNS if name not in {
                "State", "Patient Number", "Denial Category", "Denial Count", "Denial Amount",
                "Payer Name", "Units", "CPT Modifier"}},
        })
    buffer = io.StringIO()
    pd.DataFrame(rows).to_csv(buffer, index=False)

    client.post(
        "/api/v1/datasets/upload",
        files={"file": ("blank-mod.csv", buffer.getvalue().encode(), "text/csv")},
    )

    with Session(engine) as session:
        modifiers = {row.cpt_modifier for row in session.query(DenialRecord).all()}

    assert modifiers == {None}
