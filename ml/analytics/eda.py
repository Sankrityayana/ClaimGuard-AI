import math

import pandas as pd

from ml.data.dictionary import target_column

# Ordered bands, so a chart cannot reorder them and a reader can compare.
AMOUNT_BINS = (0, 50, 100, 250, 500, 1000, math.inf)
AMOUNT_LABELS = ("1-50", "51-100", "101-250", "251-500", "501-1000", "1000+")


def _denied(frame):
    return frame[frame["Denial Count"] > 0]


def category_counts(frame):
    # Only denied rows carry a label, so the denominator is the denied count, not the file.
    denied = _denied(frame)
    counts = denied[target_column()].value_counts(dropna=True)
    total = int(counts.sum())
    return [
        {
            "category": str(name),
            "denials": int(count),
            "share": round(int(count) / total, 4) if total else None,
        }
        for name, count in counts.items()
    ]


def _breakdown(frame, column):
    rows = []
    for value, group in frame.groupby(column, dropna=False, sort=True):
        denied = int((group["Denial Count"] > 0).sum())
        rows.append(
            {
                "value": str(value),
                "rows": int(len(group)),
                "denied": denied,
                "rate": round(denied / len(group), 4) if len(group) else None,
            }
        )
    return rows


def payer_breakdown(frame):
    return _breakdown(frame, "Payer Name")


def location_breakdown(frame):
    return _breakdown(frame, "Location Name")


def pos_breakdown(frame):
    return _breakdown(frame, "Medicare POS Number")


def amount_bands(frame):
    # Bands are computed on denied rows only: a zero-amount row was never a denial.
    denied = _denied(frame)
    amounts = denied["Denial Amount"].fillna(0)
    cut = pd.cut(amounts, bins=list(AMOUNT_BINS), labels=list(AMOUNT_LABELS), right=True)
    counts = cut.value_counts().reindex(AMOUNT_LABELS, fill_value=0)
    total = int(counts.sum())
    return [
        {
            "band": label,
            "denials": int(count),
            "share": round(int(count) / total, 4) if total else None,
        }
        for label, count in counts.items()
    ]


def cramers_v(frame, column):
    # Association between two categorical columns, computed without scipy: chi-square on
    # the contingency table, then the bias-corrected Cramer's V.
    table = pd.crosstab(frame[column], frame[target_column()])
    if table.empty:
        return None

    observed = table.to_numpy(dtype=float)
    total = observed.sum()
    expected = observed.sum(axis=1, keepdims=True) @ observed.sum(axis=0, keepdims=True) / total
    with_expected = expected > 0
    chi2 = float(((observed - expected) ** 2 / expected)[with_expected].sum())

    n = total
    phi2 = chi2 / n
    rows, cols = observed.shape
    # Bias correction, otherwise V is inflated on small or unbalanced tables.
    phi2_corrected = max(0.0, phi2 - (cols - 1) * (rows - 1) / (n - 1))
    rows_corrected = rows - (rows - 1) ** 2 / (n - 1)
    cols_corrected = cols - (cols - 1) ** 2 / (n - 1)
    denominator = min(rows_corrected - 1, cols_corrected - 1)
    if denominator <= 0:
        return None
    return round(math.sqrt(phi2_corrected / denominator), 4)


def associations(frame):
    # Every usable categorical dimension against the label, strongest first.
    columns = ("Payer Name", "(Non)Facility", "Medicare POS Number", "Location Name", "Cpt Code")
    # Only score columns that are actually present: a caller may pass a narrower frame.
    present = [name for name in columns if name in frame.columns]
    values = [(name, cramers_v(frame, name)) for name in present]
    scored = [(name, value) for name, value in values if value is not None]
    return [
        {"column": name, "cramers_v": value}
        for name, value in sorted(scored, key=lambda item: (-item[1], item[0]))
    ]
