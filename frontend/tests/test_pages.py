from pathlib import Path

from frontend.api_client import ApiError

# AppTest resolves a relative script path against this file, so the pages are addressed
# absolutely rather than relative to the repository root.
ROOT = Path(__file__).resolve().parents[2]
PAGES = [
    str(ROOT / "frontend/pages/1_Upload.py"),
    str(ROOT / "frontend/pages/2_Overview.py"),
    str(ROOT / "frontend/pages/3_Breakdowns.py"),
]


class FakeClient:
    def __init__(self, fail_with=None):
        self.fail_with = fail_with

    def _maybe_fail(self):
        if self.fail_with is not None:
            raise self.fail_with

    def list_datasets(self, limit=50):
        self._maybe_fail()
        return {"items": [{"id": 1, "filename": "book.xlsx", "rows": 8}], "total": 1}

    def overview(self, dataset_id):
        self._maybe_fail()
        return {
            "dataset_id": dataset_id,
            "rows": 132758,
            "denied": 2263,
            "denied_with_amount": 2189,
            "rate": 0.017,
            "rate_by_amount": 0.0165,
            "by_payer": {
                "Medicare": {"rows": 60000, "denied": 1400, "rate": 0.0233},
                "Commercial": {"rows": 72758, "denied": 800, "rate": 0.011},
            },
        }

    def denials(self, dataset_id, dimension):
        self._maybe_fail()
        return {"dimension": dimension, "items": [{"value": "Medicare", "denials": 1400}]}

    def upload_dataset(self, filename, content, sheet="Flat Data"):
        self._maybe_fail()
        return {"id": 1, "rows": 8, "sha256": "a" * 64}


def run_page(path, monkeypatch, fake):
    from streamlit.testing.v1 import AppTest

    import frontend.ui

    monkeypatch.setattr(frontend.ui, "get_client", lambda: fake)
    app = AppTest.from_file(path, default_timeout=30)
    return app.run()


def test_the_upload_page_renders(monkeypatch):
    app = run_page(PAGES[0], monkeypatch, FakeClient())

    assert not app.exception
    assert app.header[0].value == "Upload a workbook"


def test_the_overview_page_renders_the_rate(monkeypatch):
    app = run_page(PAGES[1], monkeypatch, FakeClient())

    assert not app.exception
    deltas = [metric.delta for metric in app.metric]
    assert "1.70%" in deltas
    assert "1.65%" in deltas


def test_the_overview_page_shows_the_dataset_picker(monkeypatch):
    app = run_page(PAGES[1], monkeypatch, FakeClient())

    assert any("book.xlsx" in option for option in app.selectbox[0].options)


def test_the_breakdown_page_renders(monkeypatch):
    app = run_page(PAGES[2], monkeypatch, FakeClient())

    assert not app.exception
    assert app.radio[0].options == ["Payer", "Location", "Place of service", "Category"]


def test_the_breakdown_page_switches_dimension(monkeypatch):
    app = run_page(PAGES[2], monkeypatch, FakeClient())
    app.radio[0].set_value("Location").run()

    assert not app.exception


def test_a_missing_backend_shows_an_error_not_a_traceback(monkeypatch):
    # The app must render with no API running, which is how it opens on a fresh clone.
    fake = FakeClient(fail_with=ApiError(0, "unreachable", "the API is not reachable"))

    app = run_page(PAGES[1], monkeypatch, fake)

    assert not app.exception
    assert any("not reachable" in error.value for error in app.error)


def test_a_duplicate_upload_shows_the_api_message(monkeypatch):
    # AppTest cannot drive a file_uploader, so the page's upload attempt is a function the
    # test calls directly; the page only renders what it returns.
    from frontend.ui import attempt_upload

    fake = FakeClient(
        fail_with=ApiError(409, "duplicate_upload", "this file was already uploaded as dataset 1")
    )

    result, error = attempt_upload(fake, "book.xlsx", b"x", "Flat Data")

    assert result is None
    assert error.message == "this file was already uploaded as dataset 1"


def test_a_successful_upload_returns_the_dataset(monkeypatch):
    from frontend.ui import attempt_upload

    result, error = attempt_upload(FakeClient(), "book.xlsx", b"x", "Flat Data")

    assert error is None
    assert result["id"] == 1


def test_the_upload_page_shows_the_button_before_a_file_is_chosen(monkeypatch):
    app = run_page(PAGES[0], monkeypatch, FakeClient())

    assert len(app.button) == 1
    assert app.button[0].disabled is True


def test_a_field_error_names_the_field(monkeypatch):
    fake = FakeClient(fail_with=ApiError(422, "invalid_dimension", "bad dimension", "dimension"))

    app = run_page(PAGES[2], monkeypatch, fake)

    assert not app.exception
    assert any("field: dimension" in caption.value for caption in app.caption)


def test_no_page_calls_the_api_at_import(monkeypatch):
    # get_client must be called inside the render path, not at module import, or importing a
    # page would need a live backend.
    calls = []

    def exploding():
        calls.append(1)
        raise AssertionError("the client was built at import time")

    import frontend.ui

    monkeypatch.setattr(frontend.ui, "get_client", exploding)
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(PAGES[0], default_timeout=30).run()

    assert calls == []
    assert not app.exception


def test_the_overview_page_survives_the_real_payer_shape(monkeypatch):
    # The API returns by_payer as {payer: {rows, denied, rate}}. A flat {payer: count} fake
    # once hid a crash here, so this test pins the shape the server actually sends.
    from ml.analytics.summary import build_summary
    import pandas as pd
    from ml.data.dictionary import target_column

    frame = pd.DataFrame(
        {
            "Payer Name": ["Medicare", "Medicare", "Commercial", "Commercial"],
            "Denial Count": [1, 0, 1, 0],
            "Denial Amount": [50.0, 0.0, 40.0, 0.0],
            target_column(): ["Bundled", None, "Contractual", None],
        }
    )
    summary = build_summary(frame)
    assert isinstance(next(iter(summary["by_payer"].values())), dict)

    class RealShape(FakeClient):
        def overview(self, dataset_id):
            return {"dataset_id": dataset_id, **summary}

    app = run_page(PAGES[1], monkeypatch, RealShape())

    assert not app.exception
    assert any("Medicare" in str(table.value) for table in app.table)
