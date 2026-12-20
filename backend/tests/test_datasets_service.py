import io

import pandas as pd
import pytest

from app.services.datasets import UploadError, analyse_upload, read_upload
from ml.data.dictionary import ROLES

COLUMNS = list(ROLES)


def workbook_bytes(rows=6, drop=None, extra=None):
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
        else:
            data[name] = [i for i in range(rows)]
    if extra:
        data[extra] = ["x"] * rows
    buffer = io.BytesIO()
    pd.DataFrame(data).to_excel(buffer, sheet_name="Flat Data", index=False)
    return buffer.getvalue()


def test_a_valid_upload_returns_a_report_and_a_summary():
    result = analyse_upload("book.xlsx", workbook_bytes())
    report = result["report"]

    assert report["rows"] == 6
    assert report["columns"] == len(COLUMNS)
    assert report["duplicates"] == 0
    assert len(report["usable_features"]) == 7
    assert result["summary"]["rows"] == 6


def test_the_report_names_the_dropped_columns():
    report = analyse_upload("book.xlsx", workbook_bytes())["report"]

    assert "Patient Number" in report["dropped"]
    assert "CPT Desc" in report["dropped"]


def test_an_unsupported_type_is_refused():
    with pytest.raises(UploadError, match="unsupported file type"):
        analyse_upload("book.pdf", b"%PDF-1.4")


def test_an_empty_upload_is_refused():
    with pytest.raises(UploadError, match="empty"):
        analyse_upload("book.xlsx", b"")


def test_a_missing_column_is_named_in_the_error():
    with pytest.raises(UploadError, match="missing required column"):
        analyse_upload("book.xlsx", workbook_bytes(drop="Units"))


def test_an_unexpected_column_is_refused():
    with pytest.raises(UploadError, match="unexpected column"):
        analyse_upload("book.xlsx", workbook_bytes(extra="Surprise"))


def test_a_csv_upload_is_accepted():
    frame = pd.read_excel(io.BytesIO(workbook_bytes()))
    content = frame.to_csv(index=False).encode()

    report = analyse_upload("book.csv", content)["report"]

    assert report["rows"] == 6


def test_the_summary_comes_from_the_analytics_frame():
    summary = analyse_upload("book.xlsx", workbook_bytes())["summary"]

    assert summary["rows"] == 6
    assert "Patient Number" not in str(summary)


def test_read_upload_keeps_every_row():
    frame = read_upload("book.xlsx", workbook_bytes(rows=4))
    assert len(frame) == 4
