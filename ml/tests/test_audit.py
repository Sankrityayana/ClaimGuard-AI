import json

import pandas as pd
import pytest

from ml.data.audit import (
    AuditError,
    build_dictionary,
    profile_column,
    sheet_names,
    write_dictionary,
)
from ml.data.dictionary import ROLES, target_column, usable_columns

COLUMNS = list(ROLES)


def write_fixture(path, sheet="Flat Data", rows=6, drop=None, extra=None):
    data = {}
    for name in COLUMNS:
        if name == drop:
            continue
        if name == "State":
            data[name] = ["KA"] * rows
        elif name == "Patient Number":
            data[name] = [f"P{i}" for i in range(rows)]
        elif name == "Denial Category":
            data[name] = ["Information Required" if i % 2 == 0 else None for i in range(rows)]
        else:
            data[name] = [i for i in range(rows)]
    if extra:
        data[extra] = ["x"] * rows
    with pd.ExcelWriter(path) as writer:
        pd.DataFrame(data).to_excel(writer, sheet_name=sheet, index=False)
    return path


def test_every_column_is_profiled(tmp_path):
    path = write_fixture(tmp_path / "book.xlsx")

    dictionary = build_dictionary(path, "Flat Data")

    assert set(dictionary["columns"]) == set(COLUMNS)
    assert dictionary["rows"] == 6
    assert dictionary["column_count"] == len(COLUMNS)


def test_null_percentage_is_measured(tmp_path):
    path = write_fixture(tmp_path / "book.xlsx")
    dictionary = build_dictionary(path, "Flat Data")

    assert dictionary["columns"]["Denial Category"]["null_pct"] == 50.0
    assert dictionary["columns"]["Denial Category"]["nulls"] == 3


def test_nulls_are_not_counted_as_a_distinct_value(tmp_path):
    # Denial Category holds one real value plus nulls; counting null as distinct would
    # overstate the number of categories.
    path = write_fixture(tmp_path / "book.xlsx")
    dictionary = build_dictionary(path, "Flat Data")

    assert dictionary["columns"]["Denial Category"]["distinct"] == 1
    assert dictionary["columns"]["Denial Category"]["nulls"] == 3


def test_exactly_seven_columns_are_usable(tmp_path):
    path = write_fixture(tmp_path / "book.xlsx")

    assert len(build_dictionary(path, "Flat Data")["usable"]) == 7
    assert usable_columns() == [
        "(Non)Facility",
        "CPT Modifier",
        "Cpt Code",
        "Location Name",
        "Medicare POS Number",
        "Payer Name",
        "Units",
    ]


def test_the_eight_post_adjudication_columns_are_leakage():
    leakage = sorted(n for n, r in ROLES.items() if r.kind == "leakage")

    assert leakage == [
        "Adjustments",
        "CARC",
        "Denial Amount",
        "Denial Count",
        "Net Ar",
        "Payments",
        "RARC",
        "Transaction",
    ]


def test_the_four_excluded_columns_carry_a_reason():
    excluded = {n: r.reason for n, r in ROLES.items() if r.kind == "excluded"}

    assert sorted(excluded) == ["CPT Desc", "Charges", "Medicare POS Desc", "State"]
    assert all(reason for reason in excluded.values())


def test_the_target_is_unique():
    assert target_column() == "Denial Category"


def test_a_column_without_a_role_stops_the_run(tmp_path):
    path = write_fixture(tmp_path / "book.xlsx", extra="Surprise Column")

    with pytest.raises(AuditError, match="no role declared"):
        build_dictionary(path, "Flat Data")


def test_a_role_without_a_column_stops_the_run(tmp_path):
    path = write_fixture(tmp_path / "book.xlsx", drop="Units")

    with pytest.raises(AuditError, match="absent column"):
        build_dictionary(path, "Flat Data")


def test_an_unknown_sheet_is_named_in_the_error(tmp_path):
    path = write_fixture(tmp_path / "book.xlsx", sheet="Flat Data")

    with pytest.raises(AuditError, match="not found"):
        build_dictionary(path, "Sheet16")


def test_json_keys_are_sorted(tmp_path):
    # Without sort_keys the key order depends on insertion order, so a refactor could
    # silently change the file layout.
    path = write_fixture(tmp_path / "book.xlsx")
    out = tmp_path / "dict.json"

    write_dictionary(build_dictionary(path, "Flat Data"), out)

    loaded = json.loads(out.read_text())
    assert list(loaded) == sorted(loaded)
    assert list(loaded["columns"]) == sorted(loaded["columns"])


def test_null_percentage_is_rounded_to_two_places(tmp_path):
    # 1 of 3 is 33.333...; the rounding is part of the contract, not an accident.
    path = write_fixture(tmp_path / "book.xlsx", rows=3)
    frame = pd.read_excel(path, sheet_name="Flat Data")
    frame.loc[0, "Units"] = None
    frame.to_excel(path, sheet_name="Flat Data", index=False)

    dictionary = build_dictionary(path, "Flat Data")

    assert dictionary["columns"]["Units"]["null_pct"] == 33.33


def test_two_targets_are_rejected(monkeypatch):
    from ml.data import dictionary as module

    monkeypatch.setitem(module.ROLES, "Units", module.Role(module.TARGET, "second target"))
    with pytest.raises(ValueError, match="exactly one target"):
        module.target_column()


def test_two_runs_write_identical_bytes(tmp_path):
    path = write_fixture(tmp_path / "book.xlsx")
    first, second = tmp_path / "a.json", tmp_path / "b.json"

    write_dictionary(build_dictionary(path, "Flat Data"), first)
    write_dictionary(build_dictionary(path, "Flat Data"), second)

    assert first.read_bytes() == second.read_bytes()


def test_the_written_json_round_trips(tmp_path):
    path = write_fixture(tmp_path / "book.xlsx")
    out = tmp_path / "dict.json"

    write_dictionary(build_dictionary(path, "Flat Data"), out)

    loaded = json.loads(out.read_text())
    assert loaded["sheet"] == "Flat Data"
    assert "Denial Category" in loaded["columns"]


def test_sheet_names_are_listed(tmp_path):
    path = write_fixture(tmp_path / "book.xlsx")
    assert sheet_names(path) == ["Flat Data"]


def test_profile_handles_an_empty_series():
    series = pd.Series([], dtype="object")
    profile = profile_column(series)

    assert profile["null_pct"] == 0.0
    assert profile["distinct"] == 0


def test_a_whitespace_cell_is_profiled_as_missing(tmp_path):
    # isna() does not see a space, so the profile must normalise before counting.
    path = write_fixture(tmp_path / "book.xlsx", rows=4)
    frame = pd.read_excel(path, sheet_name="Flat Data")
    frame["Units"] = [" ", " ", " ", " "]
    frame.to_excel(path, sheet_name="Flat Data", index=False)

    dictionary = build_dictionary(path, "Flat Data")

    assert dictionary["columns"]["Units"]["null_pct"] == 100.0
    assert dictionary["columns"]["Units"]["distinct"] == 0
