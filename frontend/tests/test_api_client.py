import pytest
import requests

from frontend.api_client import ApiClient, ApiError

BASE = "http://localhost:8000"


class FakeResponse:
    def __init__(self, status=200, payload=None, text="", content_type="application/json"):
        self.status_code = status
        self._payload = payload if payload is not None else {}
        self.text = text
        self.headers = {"content-type": content_type}

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


@pytest.fixture
def captured(monkeypatch):
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append({"method": method, "url": url, **kwargs})
        return FakeResponse(payload={"ok": True})

    monkeypatch.setattr(requests, "request", fake_request)
    return calls


def test_the_token_is_sent_on_post(captured):
    ApiClient(BASE, "secret-token").upload_dataset("book.xlsx", b"x")

    assert captured[0]["headers"]["Authorization"] == "Bearer secret-token"


def test_the_token_is_not_sent_on_get(captured):
    # A token in a GET ends up in access logs and browser history.
    ApiClient(BASE, "secret-token").list_datasets()

    assert "Authorization" not in captured[0]["headers"]


def test_a_get_returns_the_parsed_body(captured):
    assert ApiClient(BASE, "t").list_datasets() == {"ok": True}


def test_an_error_body_becomes_a_typed_error(monkeypatch):
    monkeypatch.setattr(
        requests,
        "request",
        lambda *a, **k: FakeResponse(
            status=409,
            payload={
                "error": {
                    "code": "duplicate_upload",
                    "message": "already here",
                    "field": None,
                }
            },
        ),
    )

    with pytest.raises(ApiError) as caught:
        ApiClient(BASE, "t").upload_dataset("b.xlsx", b"x")

    assert caught.value.status == 409
    assert caught.value.code == "duplicate_upload"
    assert caught.value.message == "already here"


def test_an_error_without_a_body_still_raises(monkeypatch):
    monkeypatch.setattr(
        requests,
        "request",
        lambda *a, **k: FakeResponse(status=500, payload=ValueError("no json")),
    )

    with pytest.raises(ApiError) as caught:
        ApiClient(BASE, "t").health()

    assert caught.value.code == "http_error"
    assert "500" in caught.value.message


def test_a_timeout_becomes_an_api_error(monkeypatch):
    def slow(*_args, **_kwargs):
        raise requests.Timeout()

    monkeypatch.setattr(requests, "request", slow)

    with pytest.raises(ApiError) as caught:
        ApiClient(BASE, "t", timeout=5).health()

    assert caught.value.code == "timeout"
    assert "5s" in caught.value.message


def test_an_unreachable_api_becomes_an_api_error(monkeypatch):
    def broken(*_args, **_kwargs):
        raise requests.ConnectionError()

    monkeypatch.setattr(requests, "request", broken)

    with pytest.raises(ApiError) as caught:
        ApiClient(BASE, "t").health()

    assert caught.value.code == "unreachable"


def test_a_csv_response_returns_text(monkeypatch):
    monkeypatch.setattr(
        requests,
        "request",
        lambda *a, **k: FakeResponse(text="a,b\n1,2", content_type="text/csv"),
    )

    assert ApiClient(BASE, "t")._request("GET", "/x") == "a,b\n1,2"


def test_the_timeout_is_passed_to_every_call(captured):
    ApiClient(BASE, "t", timeout=7).overview(1)

    assert captured[0]["timeout"] == 7


def test_training_gets_a_longer_timeout_than_a_page_load(captured):
    # Four models over every labelled row takes far longer than a GET; a shared 30s limit
    # made training look like a failure while it was still running.
    from frontend.api_client import TRAIN_TIMEOUT

    ApiClient(BASE, "t").train_model(1)

    assert captured[0]["timeout"] == TRAIN_TIMEOUT
    assert TRAIN_TIMEOUT > ApiClient(BASE, "t").timeout


def test_a_get_keeps_the_short_timeout(captured):
    ApiClient(BASE, "t", timeout=30).list_datasets()

    assert captured[0]["timeout"] == 30


def test_a_timeout_names_the_limit_that_applied(monkeypatch):
    # A per-call limit must be the one reported, or the message sends you looking at the
    # wrong setting.
    def slow(*_args, **_kwargs):
        raise requests.Timeout()

    monkeypatch.setattr(requests, "request", slow)

    with pytest.raises(ApiError) as caught:
        ApiClient(BASE, "t", timeout=30).train_model(1)

    assert "300s" in caught.value.message


def test_a_streamlit_secret_is_used_when_the_environment_is_empty(monkeypatch):
    # Streamlit Cloud's dashboard secrets land in st.secrets, not os.environ.
    import streamlit as st

    from frontend.api_client import _setting

    monkeypatch.delenv("API_BASE_URL", raising=False)
    monkeypatch.setattr(st, "secrets", {"API_BASE_URL": "https://api.example"}, raising=False)

    assert _setting("API_BASE_URL", "http://localhost:8000") == "https://api.example"


def test_the_environment_wins_over_a_secret(monkeypatch):
    import streamlit as st

    from frontend.api_client import _setting

    monkeypatch.setenv("API_BASE_URL", "http://localhost:9000")
    monkeypatch.setattr(st, "secrets", {"API_BASE_URL": "https://api.example"}, raising=False)

    assert _setting("API_BASE_URL") == "http://localhost:9000"


def test_the_upload_gets_a_longer_timeout_than_a_page_load(monkeypatch):
    # An 18 MB workbook takes ~15s to parse and the free API host may be waking up first.
    from frontend.api_client import UPLOAD_TIMEOUT, ApiClient

    captured = []

    def fake_request(method, url, **kwargs):
        captured.append(kwargs)
        return type("R", (), {"status_code": 200, "headers": {"content-type": "application/json"},
                              "json": lambda self: {}})()

    monkeypatch.setattr("requests.request", fake_request)
    ApiClient(BASE, "t").upload_dataset("a.xlsx", b"x")

    assert captured[0]["timeout"] == UPLOAD_TIMEOUT
    assert UPLOAD_TIMEOUT > ApiClient(BASE, "t").timeout
