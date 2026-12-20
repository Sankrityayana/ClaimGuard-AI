import pandas as pd

from frontend.view import format_eda, format_summary
from ml.analytics.summary import _rate, build_summary
from ml.data.dictionary import target_column


def frame(rows=10, denied_every=5, zero_amount=()):
    categories = [f"Cat {i}" for i in range(rows)]
    denied_flags = [1 if i % denied_every == 0 else 0 for i in range(rows)]
    return pd.DataFrame(
        {
            "Payer Name": ["Medicare" if i % 2 == 0 else "Commercial" for i in range(rows)],
            "Denial Count": denied_flags,
            "Denial Amount": [
                0.0 if (i in zero_amount or not denied_flags[i]) else 50.0 for i in range(rows)
            ],
            target_column(): [categories[i] if denied_flags[i] else None for i in range(rows)],
        }
    )


def test_the_summary_carries_a_rate_and_its_denominator():
    summary = build_summary(frame(rows=10, denied_every=5))

    assert summary["rows"] == 10
    assert summary["denied"] == 2
    assert summary["rate"] == 0.2


def test_an_empty_frame_reports_none_not_zero():
    summary = build_summary(frame(rows=0))

    assert summary["rows"] == 0
    assert summary["rate"] is None
    assert summary["rate_by_amount"] is None


def test_both_denial_definitions_are_reported():
    # Row 0 is denied but carries a zero amount, so the two counts differ.
    summary = build_summary(frame(rows=10, denied_every=5, zero_amount=(0,)))

    assert summary["denied"] == 2
    assert summary["denied_with_amount"] == 1
    assert summary["rate"] == 0.2
    assert summary["rate_by_amount"] == 0.1


def test_per_payer_rows_sum_to_the_total():
    summary = build_summary(frame(rows=10, denied_every=5))
    payer_rows = sum(stats["rows"] for stats in summary["by_payer"].values())
    payer_denied = sum(stats["denied"] for stats in summary["by_payer"].values())

    assert payer_rows == summary["rows"]
    assert payer_denied == summary["denied"]


def test_payers_are_sorted():
    summary = build_summary(frame(rows=10))
    assert list(summary["by_payer"]) == ["Commercial", "Medicare"]


def test_the_labelled_count_matches_the_denied_count():
    summary = build_summary(frame(rows=10, denied_every=5))
    assert summary["labelled"] == summary["denied"]


def test_a_payer_with_no_rows_gets_no_rate():
    summary = build_summary(frame(rows=0))
    assert summary["by_payer"] == {}


def test_the_summary_carries_no_patient_identifier():
    summary = build_summary(frame(rows=10))
    assert "Patient Number" not in str(summary)


def test_format_summary_shows_the_rate_as_a_percentage():
    view = format_summary(build_summary(frame(rows=10, denied_every=5)))

    assert "20.00%" in view["headline"]
    assert "2" in view["headline"]
    assert "10" in view["headline"]


def test_format_summary_says_no_data_when_empty():
    view = format_summary(build_summary(frame(rows=0)))

    assert "no data" in view["headline"]
    assert view["payers"] == []


def test_format_summary_renders_every_payer():
    view = format_summary(build_summary(frame(rows=10)))

    assert [row["payer"] for row in view["payers"]] == ["Commercial", "Medicare"]


def test_the_rate_helper_refuses_to_divide_by_zero():
    # The early return covers an empty frame; this covers the helper itself.
    assert _rate(0, 0) is None
    assert _rate(3, 4) == 0.75


def test_format_eda_says_no_data_when_a_share_is_none():
    empty = {"categories": [], "payers": [], "locations": [], "bands": [], "associations": []}
    view = format_eda(empty)

    assert view["categories"] == []
    assert view["bands"] == []


def test_format_eda_renders_none_as_no_data():
    eda = {
        "categories": [{"category": "Bundled", "denials": 0, "share": None}],
        "payers": [{"value": "Medicare", "rows": 0, "denied": 0, "rate": None}],
        "locations": [{"value": "Site 1", "rows": 0, "denied": 0, "rate": None}],
        "bands": [{"band": "1-50", "denials": 0, "share": None}],
        "associations": [],
    }

    view = format_eda(eda)

    assert view["categories"][0]["share"] == "no data"
    assert view["payers"][0]["rate"] == "no data"
    assert view["locations"][0]["rate"] == "no data"
    assert view["bands"][0]["share"] == "no data"
