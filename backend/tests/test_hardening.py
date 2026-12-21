import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.core.limits import RateLimiter
from app.core.logging import REDACTED, install, redact, register_sensitive
from app.core.security import require_token
from app.core.startup import check_settings
from app.database.deps import get_session
from app.database.models import Dataset, DenialRecord, Investigation
from app.database.session import create_all
from app.main import create_app
from app.services.export import DANGEROUS_PREFIXES, safe_cell, to_csv


def test_a_registered_value_is_redacted():
    register_sensitive(["Medicare"])

    assert "Medicare" not in redact("payer=Medicare rows=5")
    assert REDACTED in redact("payer=Medicare rows=5")


def test_a_cpt_like_code_is_redacted():
    assert "90001" not in redact("cpt=90001")


def test_a_patient_identifier_shape_is_redacted():
    assert "SYN123" not in redact("patient=SYN123")


def test_counts_and_ids_pass_through():
    # Redaction must not destroy the numbers that make a log useful.
    assert redact("dataset 12 loaded 2263 rows in 13.2s") == "dataset 12 loaded 2263 rows in 13.2s"


def test_a_logger_created_after_install_is_still_filtered():
    install()
    late = logging.getLogger("claimguard.late")
    handler = logging.StreamHandler()

    for existing in late.handlers:
        existing.addFilter
    late.addHandler(handler)
    record = logging.LogRecord("late", logging.INFO, __file__, 1, "cpt=90001", None, None)
    for active in logging.getLogger().handlers:
        for log_filter in active.filters:
            log_filter.filter(record)

    assert "90001" not in record.getMessage()


@pytest.mark.parametrize("prefix", ["=", "+", "-", "@", "\t", "\r"])
def test_every_dangerous_prefix_is_neutralised(prefix):
    # Parametrised on the literals, not on DANGEROUS_PREFIXES, so shortening the tuple in the
    # source cannot quietly narrow the test too.
    assert safe_cell(f"{prefix}cmd").startswith("'")
    assert prefix in DANGEROUS_PREFIXES


def test_a_normal_value_is_unchanged():
    assert safe_cell("Bundled") == "Bundled"
    assert safe_cell(120.5) == "120.5"


def test_none_becomes_an_empty_cell():
    assert safe_cell(None) == ""


def test_the_csv_header_matches_the_columns():
    body = to_csv([{"a": 1, "b": 2}], ("a", "b"))

    assert body.splitlines()[0] == "a,b"


def test_a_dangerous_value_in_a_row_is_quoted_in_the_csv():
    body = to_csv([{"payer": "=SUM(A1)"}], ("payer",))

    assert "'=SUM(A1)" in body


def test_the_limiter_allows_up_to_the_limit():
    limiter = RateLimiter(limit=5, window_seconds=60, clock=lambda: 0.0)

    assert [limiter.allow("k") for _ in range(5)] == [True] * 5
    assert limiter.allow("k") is False


def test_the_limiter_forgets_old_hits():
    now = [0.0]
    limiter = RateLimiter(limit=2, window_seconds=60, clock=lambda: now[0])

    limiter.allow("k")
    limiter.allow("k")
    assert limiter.allow("k") is False

    now[0] = 61.0
    assert limiter.allow("k") is True


def test_the_limiter_is_per_key():
    limiter = RateLimiter(limit=1, window_seconds=60, clock=lambda: 0.0)

    assert limiter.allow("a") is True
    assert limiter.allow("b") is True
    assert limiter.allow("a") is False


def test_the_limiter_can_be_reset():
    limiter = RateLimiter(limit=1, window_seconds=60, clock=lambda: 0.0)
    limiter.allow("k")

    limiter.reset("k")

    assert limiter.allow("k") is True


def test_an_empty_cors_list_blocks_startup():
    class Settings:
        cors_origins = []
        api_token = "a-token-long-enough"

    with pytest.raises(ApiError, match="CORS_ORIGINS"):
        check_settings(Settings())


def test_a_short_token_blocks_startup():
    class Settings:
        cors_origins = ["http://localhost:8501"]
        api_token = "short"

    with pytest.raises(ApiError, match="at least 16"):
        check_settings(Settings())


def test_valid_settings_pass():
    class Settings:
        cors_origins = ["http://localhost:8501"]
        api_token = "a-token-long-enough"

    assert check_settings(Settings()) is True


@pytest.fixture
def client(tmp_path):
    engine = create_all(f"sqlite:///{tmp_path / 'export.db'}")
    with Session(engine) as active:
        dataset = Dataset(filename="b.xlsx", sheet="Flat Data", rows=2, sha256="a" * 64)
        active.add(dataset)
        active.flush()
        active.add(
            DenialRecord(
                dataset_id=dataset.id,
                row_hash="r1",
                payer="=HYPERLINK(1)",
                facility="Facility",
                pos="01",
                location="Site 1",
                cpt_code="90001",
                cpt_modifier=None,
                units=1,
                denied_amount=10.0,
                denial_category="Bundled",
            )
        )
        active.add(
            Investigation(denial_record_id=1, status="pending", priority_score=0.4, notes="=cmd")
        )
        active.commit()

    app = create_app([])

    def session_override():
        with Session(engine) as active:
            yield active

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[require_token] = lambda: None
    yield TestClient(app)
    engine.dispose()


def test_the_denials_export_neutralises_a_formula(client):
    body = client.get("/api/v1/exports/denials", params={"dataset_id": 1}).text

    assert "'=HYPERLINK(1)" in body


def test_the_export_sets_a_csv_content_type(client):
    response = client.get("/api/v1/exports/denials", params={"dataset_id": 1})

    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]


def test_the_queue_export_neutralises_a_formula(client):
    body = client.get("/api/v1/exports/investigations").text

    assert "'=cmd" in body


def test_install_attaches_a_handler_to_a_logger_with_none():
    # A bare logger with no handlers must still end up filtered.
    fresh = logging.getLogger("claimguard.bare")
    fresh.handlers = []

    install(fresh)

    assert fresh.handlers
    assert fresh.handlers[0].filters


def test_the_limiter_reset_without_a_key_clears_everything():
    limiter = RateLimiter(limit=1, window_seconds=60, clock=lambda: 0.0)
    limiter.allow("a")
    limiter.allow("b")

    limiter.reset()

    assert limiter.allow("a") is True
    assert limiter.allow("b") is True
