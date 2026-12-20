import io
from pathlib import Path

import pandas as pd

from ml.analytics import eda
from ml.analytics.summary import build_summary
from ml.data.dictionary import ROLES
from ml.data.ingest import analytics_frame
from ml.data.validate import ValidationError, validate

ALLOWED_SUFFIXES = {".xlsx", ".csv"}


class UploadError(Exception):
    # The upload itself is unusable, before any column is looked at.
    pass


def read_upload(filename, content, sheet="Flat Data"):
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise UploadError(f"unsupported file type {suffix!r}; allowed: .xlsx, .csv")
    if not content:
        raise UploadError("the uploaded file is empty")

    buffer = io.BytesIO(content)
    if suffix == ".csv":
        return pd.read_csv(buffer)
    return pd.read_excel(buffer, sheet_name=sheet)


def analyse_upload(filename, content, sheet="Flat Data"):
    # One parse, one report, one summary. Parsing an 18 MB workbook twice in a request
    # exhausted the sandbox, so the page must not call two functions that each read it.
    frame = read_upload(filename, content, sheet=sheet)
    try:
        report = validate(frame)
    except ValidationError as exc:
        raise UploadError(str(exc)) from exc

    analytics = analytics_frame(frame)
    summary = build_summary(analytics)
    breakdown = {
        "categories": eda.category_counts(analytics),
        "payers": eda.payer_breakdown(analytics),
        "locations": eda.location_breakdown(analytics),
        "pos": eda.pos_breakdown(analytics),
        "bands": eda.amount_bands(analytics),
        "associations": eda.associations(analytics),
    }
    return {
        "report": {
            "rows": report.rows,
            "columns": report.columns,
            "duplicates": report.duplicates,
            "high_null": list(report.high_null),
            "usable_features": list(report.usable_features),
            "dropped": sorted(
                n for n, r in ROLES.items() if r.kind in ("identifier", "excluded")
            ),
        },
        "summary": summary,
        "eda": breakdown,
        "frame": frame,
    }
