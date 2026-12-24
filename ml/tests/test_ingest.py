import pandas as pd
import pytest

from ml.data.dictionary import ROLES, target_column, usable_columns
from ml.data.ingest import analytics_frame, dropped_columns, ingest, modelling_frame
from ml.data.validate import MAX_NULL_PCT, ValidationError, validate
from scripts.seed_sample import build

COLUMNS = list(ROLES)


def frame(rows=6, drop=None, extra=None, deny_every=2):
    data = {}
    for name in COLUMNS:
        if name == drop:
            continue
        if name == "State":
            data[name] = ["KA"] * rows
        elif name == "Patient Number":
            data[name] = [f"P{i // 2}" for i in range(rows)]
        elif name == "Denial Category":
            data[name] = ["Bundled" if i % deny_every == 0 else None for i in range(rows)]
        elif name == "Denial Count":
            data[name] = [1 if i % deny_every == 0 else 0 for i in range(rows)]
        elif name == "Charges":
            data[name] = [0 if i % deny_every == 0 else 100 for i in range(rows)]
        elif name == "CPT Modifier":
            data[name] = [None] * rows
        else:
            data[name] = [i for i in range(rows)]
    if extra:
        data[extra] = ["x"] * rows
    return pd.DataFrame(data)


def test_a_valid_frame_reports_clean():
    report = validate(frame())

    assert report.ok
    assert report.rows == 6
    assert report.columns == len(COLUMNS)
    assert report.duplicates == 0


def test_a_missing_column_is_named():
    with pytest.raises(ValidationError, match="missing required column"):
        validate(frame(drop="Units"))


def test_an_unexpected_column_is_refused():
    with pytest.raises(ValidationError, match="unexpected column"):
        validate(frame(extra="Surprise"))


def test_high_nulls_are_reported_for_usable_columns():
    # CPT Modifier is null in every fixture row, so it must be reported.
    report = validate(frame())

    assert ("CPT Modifier", 100.0) in report.high_null
    assert MAX_NULL_PCT == 20.0


def test_nulls_in_leakage_columns_are_not_reported():
    # RARC is mostly empty in the real file; reporting it would be noise.
    report = validate(frame())

    assert not any(name == "RARC" for name, _ in report.high_null)


def test_whole_row_duplicates_are_counted():
    doubled = pd.concat([frame(), frame()], ignore_index=True)

    report = validate(doubled)

    assert report.duplicates == len(frame())


def test_usable_features_are_reported():
    assert validate(frame()).usable_features == tuple(usable_columns())


def test_modelling_frame_keeps_only_usable_and_target():
    cleaned = modelling_frame(frame())

    assert list(cleaned.columns) == usable_columns() + [target_column()]
    assert "Patient Number" not in cleaned.columns
    assert "Denial Amount" not in cleaned.columns


def test_modelling_frame_drops_unlabelled_rows():
    cleaned = modelling_frame(frame(rows=6, deny_every=2))

    assert len(cleaned) == 3
    assert cleaned[target_column()].notna().all()


def test_analytics_frame_keeps_every_row_and_the_denial_amount():
    cleaned = analytics_frame(frame(rows=6))

    assert len(cleaned) == 6
    assert "Denial Amount" in cleaned.columns
    assert "Patient Number" not in cleaned.columns


def test_dropped_columns_names_the_identifier_and_exclusions():
    assert dropped_columns() == [
        "CPT Desc",
        "Charges",
        "Medicare POS Desc",
        "Patient Number",
        "State",
    ]


def test_ingest_returns_a_frame_and_a_report(tmp_path):
    path = tmp_path / "book.xlsx"
    frame().to_excel(path, sheet_name="Flat Data", index=False)

    loaded, report = ingest(path)

    assert len(loaded) == 6
    assert report.ok


def test_ingest_rejects_a_bad_sheet(tmp_path):
    path = tmp_path / "book.xlsx"
    frame().to_excel(path, sheet_name="Other", index=False)

    with pytest.raises(Exception, match="not found"):
        ingest(path)


def test_the_synthetic_sample_matches_the_schema():
    sample = build(rows=50)

    assert list(sample.columns) == COLUMNS
    assert len(sample) == 50


def test_the_synthetic_sample_is_deterministic():
    first = build(rows=50, seed=3)
    second = build(rows=50, seed=3)

    assert first.equals(second)


def test_the_synthetic_sample_has_both_denied_and_clean_rows():
    sample = build(rows=200)

    denied = sample[sample[target_column()].notna()]
    assert len(denied) > 0
    assert len(denied) < len(sample)


def test_the_synthetic_sample_validates_against_the_dictionary():
    report = validate(build(rows=200))

    assert report.ok
    assert report.duplicates == 0


def test_the_synthetic_sample_uses_no_real_patient_identifiers():
    sample = build(rows=30)

    assert sample["Patient Number"].str.startswith("SYN").all()


def test_a_whitespace_label_counts_as_missing():
    # The real workbook stores blanks as a single space, which isna() does not count.
    blank = frame(rows=4)
    blank["Denial Category"] = [" ", " ", "Bundled", " "]

    report = validate(blank)

    assert ("Denial Category", 75.0) in report.high_null


def test_ingest_drops_rows_whose_label_is_a_space(tmp_path):
    path = tmp_path / "book.xlsx"
    blank = frame(rows=4)
    blank["Denial Category"] = [" ", " ", "Bundled", " "]
    blank.to_excel(path, sheet_name="Flat Data", index=False)

    loaded, _ = ingest(path)

    assert len(modelling_frame(loaded)) == 1


def test_a_value_longer_than_the_column_is_refused():
    # SQLite ignores VARCHAR lengths and Postgres enforces them; the upload must not let a
    # value through that the column cannot hold.
    data = frame()
    data["Medicare POS Number"] = ["X" * 40] * len(data["Units"])

    with pytest.raises(ValidationError, match="limit is 10"):
        validate(pd.DataFrame(data))


def test_fractional_units_are_refused():
    data = frame()
    data["Units"] = [1.5] * len(data["Units"])

    with pytest.raises(ValidationError, match="fractional"):
        validate(pd.DataFrame(data))


def test_negative_and_overflowing_units_are_refused():
    for bad in (-1, 3_000_000_000):
        data = frame()
        data["Units"] = [bad] * len(data["Units"])

        with pytest.raises(ValidationError, match="between 0 and"):
            validate(pd.DataFrame(data))


def test_text_in_a_numeric_column_is_refused():
    data = frame()
    data["Units"] = ["abc"] * len(data["Units"])

    with pytest.raises(ValidationError, match="not a number"):
        validate(pd.DataFrame(data))


def test_a_missing_denial_amount_is_refused():
    data = frame()
    data["Denial Amount"] = [None] * len(data["Units"])

    with pytest.raises(ValidationError, match="missing on some rows"):
        validate(pd.DataFrame(data))


def test_a_missing_units_value_is_refused_with_its_own_message():
    data = frame()
    data["Units"] = [None] + list(data["Units"])[1:]

    with pytest.raises(ValidationError, match="Units is missing"):
        validate(pd.DataFrame(data))


def test_a_missing_denial_count_is_refused():
    # A blank count reads as "not denied" and would disappear from every total.
    data = frame()
    data["Denial Count"] = [None] + list(data["Denial Count"])[1:]

    with pytest.raises(ValidationError, match="Denial Count is missing"):
        validate(pd.DataFrame(data))


def test_text_in_the_denial_amount_is_refused():
    data = frame()
    data["Denial Amount"] = ["abc"] * len(data["Units"])

    with pytest.raises(ValidationError, match="not a number"):
        validate(pd.DataFrame(data))


def test_an_infinite_denial_amount_is_refused():
    data = frame()
    data["Denial Amount"] = [float("inf")] * len(data["Units"])

    with pytest.raises(ValidationError, match="not a finite number"):
        validate(pd.DataFrame(data))


def test_a_blank_required_text_field_is_refused():
    # These columns are NOT NULL in the database; a blank would become "nan" or a 500.
    data = frame()
    data["Payer Name"] = [""] + list(data["Payer Name"])[1:]

    with pytest.raises(ValidationError, match="Payer Name is missing"):
        validate(pd.DataFrame(data))


def test_a_blank_patient_number_is_refused():
    data = frame()
    data["Patient Number"] = [None] + list(data["Patient Number"])[1:]

    with pytest.raises(ValidationError, match="Patient Number is missing"):
        validate(pd.DataFrame(data))
