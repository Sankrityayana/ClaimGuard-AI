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
    def __init__(self, fail_with=None, fail_on=None):
        self.fail_with = fail_with
        # fail_on names the one method that fails; a picker that also failed would disable
        # the button before the code under test ever ran.
        self.fail_on = fail_on

    def _maybe_fail(self, method="all"):
        if self.fail_with is not None and self.fail_on in (None, "all", method):
            raise self.fail_with

    def list_datasets(self, limit=50):
        self._maybe_fail("list_datasets")
        return {"items": [{"id": 1, "filename": "book.xlsx", "rows": 8}], "total": 1}

    def overview(self, dataset_id):
        self._maybe_fail("overview")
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
        self._maybe_fail("denials")
        # One shape for every dimension: value, count, rate, plus what the rate means.
        return {
            "dimension": dimension,
            "measure": "share of denials" if dimension == "category" else "denial rate",
            "items": [{"value": "Medicare", "count": 1400, "rate": 0.0198}],
        }

    def upload_dataset(self, filename, content, sheet="Flat Data"):
        self._maybe_fail("upload_dataset")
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


WORK_PAGES = [
    str(ROOT / "frontend/pages/4_Model.py"),
    str(ROOT / "frontend/pages/5_Classify.py"),
    str(ROOT / "frontend/pages/6_Queue.py"),
]


class WorkClient(FakeClient):
    # Shapes copied from backend/app/schemas/model.py, not invented.
    calls = None

    def __init__(self, fail_with=None, fail_on=None):
        super().__init__(fail_with, fail_on)
        self.calls = []

    def list_models(self):
        self._maybe_fail("list_models")
        return [
            {
                "id": 1,
                "name": "denial-classifier",
                "version": 1,
                "algorithm": "xgboost",
                "stage": "staging",
                "artifact_sha256": "a" * 64,
            }
        ]

    def model_metrics(self, model_id):
        self._maybe_fail("model_metrics")
        return {
            "model_id": model_id,
            "split": "GroupKFold(5) on hashed patient",
            "macro_f1": 0.285,
            "baseline_macro_f1": 0.031,
            "per_class": {"Bundled": 0.4, "Contractual": 0.2},
            "confusion": [[3, 1], [2, 4]],
        }

    def train_model(self, dataset_id, algorithm="xgboost", seed=7):
        self._maybe_fail("train_model")
        return {
            "id": 2,
            "name": "denial-classifier",
            "version": 2,
            "algorithm": algorithm,
            "stage": "staging",
            "artifact_sha256": "b" * 64,
        }

    def approve_model(self, model_id):
        self._maybe_fail("approve_model")
        self.calls.append(("approve_model", model_id))
        return {
            "id": model_id,
            "name": "denial-classifier",
            "version": 1,
            "algorithm": "xgboost",
            "stage": "production",
            "artifact_sha256": "a" * 64,
        }

    def records(self, dataset_id, limit=200):
        self._maybe_fail("records")
        return [
            {
                "id": 2264,
                "payer": "Medicare",
                "cpt_code": "90001",
                "denial_category": "Bundled",
                "denied_amount": 120.0,
            }
        ]

    def classify(self, record_id, model_version_id=None):
        self._maybe_fail("classify")
        return {
            "id": 7,
            "model_version_id": 1,
            "denial_record_id": record_id,
            "predicted_category": "Benefit Coverage",
            "score": 0.62,
        }

    def explanation(self, prediction_id):
        self._maybe_fail("explanation")
        return {
            "prediction_id": prediction_id,
            "predicted_category": "Benefit Coverage",
            "score": 0.62,
            "base_value": -0.034,
            "contributions": [
                {"feature": "Cpt Code", "contribution": 0.5522},
                {"feature": "Payer Name", "contribution": 0.1658},
            ],
        }

    def list_investigations(self, status=None, limit=50):
        self._maybe_fail("list_investigations")
        self.calls.append(("list_investigations", status))
        return [
            {
                "id": 1,
                "denial_record_id": 3,
                "status": status or "pending",
                "priority_score": 0.54,
                "reviewer": None,
                "notes": None,
            }
        ]

    def update_investigation(self, investigation_id, status, note=None, reviewer=None):
        self._maybe_fail("update_investigation")
        self.calls.append(("update_investigation", investigation_id, status))
        return {
            "id": investigation_id,
            "denial_record_id": 3,
            "status": status,
            "priority_score": 0.54,
            "reviewer": reviewer,
            "notes": note,
        }


def test_the_model_page_renders(monkeypatch):
    app = run_page(WORK_PAGES[0], monkeypatch, WorkClient())

    assert not app.exception
    assert app.header[0].value == "Model"


def test_the_model_page_shows_the_score_beside_the_baseline(monkeypatch):
    app = run_page(WORK_PAGES[0], monkeypatch, WorkClient())

    values = [metric.value for metric in app.metric]
    assert "0.285" in values
    assert "0.031" in values


def test_the_model_page_states_the_gap(monkeypatch):
    app = run_page(WORK_PAGES[0], monkeypatch, WorkClient())

    assert any("+0.254" in caption.value for caption in app.caption)


def test_the_model_page_shows_per_class_recall(monkeypatch):
    app = run_page(WORK_PAGES[0], monkeypatch, WorkClient())

    assert app.table


def test_the_classify_page_renders(monkeypatch):
    app = run_page(WORK_PAGES[1], monkeypatch, WorkClient())

    assert not app.exception
    assert app.header[0].value == "Classify a denial"


def test_the_classify_page_shows_contributions(monkeypatch):
    app = run_page(WORK_PAGES[1], monkeypatch, WorkClient())
    app.button[0].click().run()

    assert not app.exception
    table = app.table[0].value
    assert "Cpt Code" in table["feature"].tolist()
    assert table["contribution"].iloc[0] == 0.5522


def test_the_classify_page_warns_about_the_score(monkeypatch):
    app = run_page(WORK_PAGES[1], monkeypatch, WorkClient())
    app.button[0].click().run()

    assert any("not a calibrated" in caption.value for caption in app.caption)


def test_the_queue_page_renders(monkeypatch):
    app = run_page(WORK_PAGES[2], monkeypatch, WorkClient())

    assert not app.exception
    assert app.header[0].value == "Investigation queue"
    assert app.table


def test_the_queue_page_updates_a_status(monkeypatch):
    app = run_page(WORK_PAGES[2], monkeypatch, WorkClient())
    # 0 is the status filter, 1 the investigation, 2 the new status.
    app.selectbox[2].set_value("resolved")
    app.button[0].click().run()

    assert not app.exception
    assert any("resolved" in message.value for message in app.success)


def test_an_unapproved_model_message_is_shown_not_raised(monkeypatch):
    fake = WorkClient(
        fail_with=ApiError(409, "no_production_model", "no model is approved; train one first"),
        fail_on="classify",
    )

    app = run_page(WORK_PAGES[1], monkeypatch, fake)
    app.button[0].click().run()

    assert not app.exception
    assert any("no model is approved" in error.value for error in app.error)


def test_an_invalid_status_names_the_field(monkeypatch):
    fake = WorkClient(fail_with=ApiError(422, "invalid_status", "bad status", "status"))

    app = run_page(WORK_PAGES[2], monkeypatch, fake)

    assert not app.exception
    assert any("field: status" in caption.value for caption in app.caption)


def test_approving_from_the_page_calls_the_api(monkeypatch):
    fake = WorkClient()
    app = run_page(WORK_PAGES[0], monkeypatch, fake)
    app.button[1].click().run()

    assert not app.exception
    assert ("approve_model", 1) in fake.calls
    assert any("production" in message.value for message in app.success)


def test_the_queue_filter_is_sent_to_the_api(monkeypatch):
    fake = WorkClient()
    app = run_page(WORK_PAGES[2], monkeypatch, fake)
    app.selectbox[0].set_value("resolved").run()

    assert ("list_investigations", "resolved") in fake.calls


def test_the_queue_update_is_sent_with_the_new_status(monkeypatch):
    fake = WorkClient()
    app = run_page(WORK_PAGES[2], monkeypatch, fake)
    app.selectbox[2].set_value("escalated")
    app.button[0].click().run()

    assert ("update_investigation", 1, "escalated") in fake.calls


def test_the_overview_does_not_draw_a_trend_arrow(monkeypatch):
    # An arrow means "changed over time"; this file has no dates, so the rate must render
    # without one. delta_color="off" is the only way to keep the number and drop the arrow.
    app = run_page(PAGES[1], monkeypatch, FakeClient())

    # Streamlit carries delta_color as proto.color: 1 is the default green, 2 is off.
    colours = [metric.proto.color for metric in app.metric]

    assert colours[1] == 2
    assert colours[2] == 2


def test_the_breakdown_page_formats_rates(monkeypatch):
    app = run_page(PAGES[2], monkeypatch, FakeClient())

    table = app.table[0].value
    assert table["rate"].iloc[0].endswith("%")
    assert table["rate"].iloc[0] == "1.98%"


def test_the_breakdown_page_names_what_the_rate_means(monkeypatch):
    app = run_page(PAGES[2], monkeypatch, FakeClient())

    assert any("denial rate" in caption.value for caption in app.caption)


def test_a_page_imports_without_the_repository_root_on_sys_path():
    # Streamlit Cloud puts the main script's folder on sys.path, not the repository root; the
    # pages import `frontend.*`, so they failed there with ModuleNotFoundError.
    import subprocess
    import sys
    import textwrap

    script = textwrap.dedent(
        f"""
        import os, sys
        os.chdir("/")
        root = {str(ROOT)!r}
        sys.path = [root + "/frontend"] + [
            p for p in sys.path if p not in ("", ".") and os.path.realpath(p) != root
        ]
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file(root + "/frontend/pages/1_Upload.py", default_timeout=30)
        at.run()
        print("EXC", bool(at.exception))
        """
    )
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=180
    )

    assert "EXC False" in result.stdout, result.stdout[-400:] + result.stderr[-400:]
