import pandas as pd
import pytest

from ml.analytics.eda import (
    AMOUNT_LABELS,
    amount_bands,
    associations,
    category_counts,
    cramers_v,
    location_breakdown,
    payer_breakdown,
    pos_breakdown,
)


def frame(rows=12):
    return pd.DataFrame(
        {
            "Payer Name": ["Medicare" if i % 2 == 0 else "Commercial" for i in range(rows)],
            "Location Name": [f"Site {i % 3}" for i in range(rows)],
            "Medicare POS Number": [f"{i % 2 + 1:02d}" for i in range(rows)],
            "(Non)Facility": ["Facility"] * rows,
            "Cpt Code": [f"9{i:04d}" for i in range(rows)],
            "CPT Modifier": [None] * rows,
            "Units": [1] * rows,
            "Denial Count": [1 if i % 3 == 0 else 0 for i in range(rows)],
            "Denial Amount": [0.0 if i % 3 else float((i + 1) * 100) for i in range(rows)],
            "Denial Category": ["Bundled" if i % 3 == 0 else None for i in range(rows)],
        }
    )


def test_category_counts_only_cover_denied_rows():
    counts = category_counts(frame(rows=12))

    assert sum(row["denials"] for row in counts) == 4
    assert counts[0]["category"] == "Bundled"


def test_categories_come_from_denied_rows_only():
    # A row carrying a label but no denial count must not be counted.
    data = frame(rows=6)
    data.loc[1, "Denial Category"] = "Bundled"
    data.loc[1, "Denial Count"] = 0

    counts = category_counts(data)

    assert sum(row["denials"] for row in counts) == 2


def test_category_shares_sum_to_one():
    counts = category_counts(frame(rows=12))
    assert pytest.approx(sum(row["share"] for row in counts), abs=1e-6) == 1.0


def test_an_empty_frame_gives_no_categories():
    assert category_counts(frame(rows=0)) == []


def test_payer_breakdown_counts_rows_and_denials():
    rows = payer_breakdown(frame(rows=12))

    assert [row["value"] for row in rows] == ["Commercial", "Medicare"]
    assert sum(row["rows"] for row in rows) == 12
    assert sum(row["denied"] for row in rows) == 4


def test_location_breakdown_covers_every_row():
    rows = location_breakdown(frame(rows=12))
    assert sum(row["rows"] for row in rows) == 12


def test_pos_breakdown_is_sorted():
    rows = pos_breakdown(frame(rows=12))
    assert [row["value"] for row in rows] == sorted(row["value"] for row in rows)


def test_amount_bands_are_ordered_and_complete():
    rows = amount_bands(frame(rows=12))

    assert [row["band"] for row in rows] == list(AMOUNT_LABELS)
    assert sum(row["denials"] for row in rows) == 4


def test_amount_bands_ignore_non_denied_rows():
    # A zero-amount row was never a denial, so it must not appear in any band.
    data = frame(rows=6)
    data["Denial Count"] = [0, 0, 0, 0, 0, 0]

    rows = amount_bands(data)

    assert sum(row["denials"] for row in rows) == 0


def test_cramers_v_is_zero_for_independent_columns():
    data = pd.DataFrame(
        {
            "col": ["a", "a", "b", "b"] * 5,
            "Denial Category": ["x", "y", "x", "y"] * 5,
        }
    )

    assert cramers_v(data, "col") == pytest.approx(0.0, abs=1e-6)


def test_cramers_v_is_one_for_perfect_association():
    data = pd.DataFrame(
        {
            "col": ["a"] * 10 + ["b"] * 10,
            "Denial Category": ["x"] * 10 + ["y"] * 10,
        }
    )

    assert cramers_v(data, "col") == pytest.approx(1.0, abs=1e-6)


def test_cramers_v_is_none_when_a_column_has_one_value():
    data = frame(rows=12)
    data["(Non)Facility"] = "Facility"

    assert cramers_v(data, "(Non)Facility") is None


def test_cramers_v_is_none_when_the_label_has_one_value():
    data = frame(rows=6)
    data["Denial Category"] = "Bundled"

    assert cramers_v(data, "Payer Name") is None


def test_associations_are_sorted_by_strength():
    rows = associations(frame(rows=24))

    values = [row["cramers_v"] for row in rows]
    assert values == sorted(values, reverse=True)


def test_associations_are_ordered_by_strength_not_by_column_order():
    # Cpt Code is perfectly associated, so it must come first even though it is listed
    # last in the columns tuple.
    data = pd.DataFrame(
        {
            "Payer Name": ["a", "b"] * 10,
            "Cpt Code": ["c1"] * 10 + ["c2"] * 10,
            "Denial Category": ["x"] * 10 + ["y"] * 10,
        }
    )

    rows = associations(data)

    assert rows[0]["column"] == "Cpt Code"
    assert rows[0]["cramers_v"] > 0.9


def test_associations_skip_columns_that_cannot_be_scored():
    data = frame(rows=12)
    data["(Non)Facility"] = "Facility"

    names = [row["column"] for row in associations(data)]

    assert "(Non)Facility" not in names


def test_breakdown_keeps_a_bucket_for_missing_values():
    data = frame(rows=6)
    data.loc[0, "Location Name"] = None

    rows = location_breakdown(data)

    # Three real sites plus one bucket for the missing value.
    assert len(rows) == 4
    assert sum(row["rows"] for row in rows) == 6


def test_cramers_v_on_an_empty_frame_is_none():
    empty = pd.DataFrame({"col": [], "Denial Category": []})

    assert cramers_v(empty, "col") is None
