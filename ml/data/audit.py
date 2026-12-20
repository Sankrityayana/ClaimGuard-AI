import json
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook

from ml.data.dictionary import ROLES


class AuditError(Exception):
    # Raised when the file and the roles disagree, so the run stops instead of guessing.
    pass


def sheet_names(path):
    workbook = load_workbook(path, read_only=True)
    try:
        return list(workbook.sheetnames)
    finally:
        workbook.close()


def load_sheet(path, sheet):
    if sheet not in sheet_names(path):
        raise AuditError(f"sheet {sheet!r} not found in {Path(path).name}")
    return pd.read_excel(path, sheet_name=sheet)


def normalise(series):
    # The workbook stores blanks as a single space, which isna() does not count.
    return series.map(lambda v: None if isinstance(v, str) and not v.strip() else v)


def profile_column(series):
    series = normalise(series)
    total = len(series)
    nulls = int(series.isna().sum())
    return {
        "dtype": str(series.dtype),
        "nulls": nulls,
        # Rounded so two runs cannot differ by floating-point noise.
        "null_pct": round(nulls / total * 100, 2) if total else 0.0,
        "distinct": int(series.nunique(dropna=True)),
        "examples": [str(v) for v in series.dropna().unique()[:3]],
    }


def build_dictionary(path, sheet):
    frame = load_sheet(path, sheet)

    unknown = [c for c in frame.columns if c not in ROLES]
    if unknown:
        raise AuditError(f"no role declared for column(s): {', '.join(map(str, unknown))}")

    missing = [c for c in ROLES if c not in frame.columns]
    if missing:
        raise AuditError(f"role declared for absent column(s): {', '.join(missing)}")

    columns = {}
    for name in sorted(frame.columns):
        role = ROLES[name]
        columns[name] = {"role": role.kind, "reason": role.reason, **profile_column(frame[name])}

    return {
        "source": Path(path).name,
        "sheet": sheet,
        "rows": int(len(frame)),
        "column_count": int(len(frame.columns)),
        "usable": sorted(n for n, c in columns.items() if c["role"] == "usable"),
        "columns": columns,
    }


def write_dictionary(dictionary, out_path):
    # sort_keys and a fixed indent so a second run is byte-identical.
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text(json.dumps(dictionary, indent=2, sort_keys=True) + "\n")
