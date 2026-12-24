from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ml.data.audit import normalise
from ml.data.dictionary import ROLES

# Every column the dictionary knows about must be present; extra columns are refused
# rather than ignored, because an unexpected column is usually a wrong sheet.
REQUIRED = frozenset(ROLES)

# A required column above this share of nulls is reported, not rejected: the file is
# still usable, but the analyst should know.
MAX_NULL_PCT = 20.0

# A duplicate is a whole row repeated. Keying on a subset of columns was tried and
# reported 93% of the file as duplicated, because repeated line items are normal here.

# The database columns are VARCHAR(N) and INTEGER. SQLite ignores the limits and Postgres
# enforces them, so the upload refuses what the schema could not store.
STRING_LIMITS = {
    "Payer Name": 120,
    "(Non)Facility": 60,
    "Medicare POS Number": 10,
    "Location Name": 160,
    "Cpt Code": 20,
    "CPT Modifier": 20,
    "Denial Category": 120,
}
INT32_MAX = 2_147_483_647

# Stored in NOT NULL columns, so a blank would become a database error or the word "nan".
REQUIRED_TEXT = (
    # The identifier is hashed into the split's group key: a blank would group every such
    # row together under hash("nan").
    "Patient Number",
    "Payer Name",
    "(Non)Facility",
    "Medicare POS Number",
    "Location Name",
    "Cpt Code",
)


class ValidationError(Exception):
    # The file is unusable as supplied; the message names what to fix.
    pass


@dataclass(frozen=True)
class Report:
    rows: int
    columns: int
    missing: tuple = ()
    unknown: tuple = ()
    high_null: tuple = field(default_factory=tuple)
    duplicates: int = 0
    usable_features: tuple = ()

    @property
    def ok(self):
        return not self.missing and not self.unknown


def _blank(series):
    return normalise(series).isna()


def _not_a_number(frame, column):
    # A blank cell is missing, not wrong; text in a numeric column is wrong.
    values = frame[column]
    numeric = pd.to_numeric(values, errors="coerce")
    return numeric.isna() & ~_blank(values)


def _check_storable(frame):
    for column, limit in STRING_LIMITS.items():
        lengths = normalise(frame[column]).astype(str).str.len()
        over = lengths[lengths > limit]
        if not over.empty:
            row = int(over.index[0]) + 2
            raise ValidationError(
                f"{column} at row {row} is {int(over.iloc[0])} characters; the limit is {limit}"
            )

    for column in REQUIRED_TEXT:
        if _blank(frame[column]).any():
            raise ValidationError(f"{column} is missing on some rows")

    for column in ("Units", "Denial Count"):
        if _not_a_number(frame, column).any():
            raise ValidationError(f"{column} has a value that is not a number")
        # A blank count would read as "not denied" and vanish from every total.
        if _blank(frame[column]).any():
            raise ValidationError(f"{column} is missing on some rows")

    units = pd.to_numeric(frame["Units"], errors="coerce")
    if (units % 1 != 0).any():
        raise ValidationError("Units has a fractional value; whole units only")
    if units.min() < 0 or units.max() > INT32_MAX:
        raise ValidationError(f"Units must be between 0 and {INT32_MAX}")

    if _not_a_number(frame, "Denial Amount").any():
        raise ValidationError("Denial Amount has a value that is not a number")
    amount = pd.to_numeric(frame["Denial Amount"], errors="coerce")
    if amount.isna().any():
        raise ValidationError("Denial Amount is missing on some rows")
    if not np.isfinite(amount).all():
        raise ValidationError("Denial Amount has a value that is not a finite number")


def validate(frame):
    missing = tuple(sorted(REQUIRED - set(frame.columns)))
    unknown = tuple(sorted(str(c) for c in frame.columns if c not in REQUIRED))
    if missing:
        raise ValidationError(f"missing required column(s): {', '.join(missing)}")
    if unknown:
        raise ValidationError(f"unexpected column(s): {', '.join(unknown)}")

    _check_storable(frame)

    high_null = []
    for name, role in ROLES.items():
        if role.kind in ("identifier", "leakage"):
            continue
        pct = float(round(normalise(frame[name]).isna().mean() * 100, 2))
        if pct > MAX_NULL_PCT:
            high_null.append((name, pct))

    # Row hashing allocates far less than duplicated() over 21 mixed columns.
    duplicates = int(pd.util.hash_pandas_object(frame, index=False).duplicated().sum())

    return Report(
        rows=int(len(frame)),
        columns=int(len(frame.columns)),
        high_null=tuple(sorted(high_null)),
        duplicates=duplicates,
        usable_features=tuple(sorted(n for n, r in ROLES.items() if r.kind == "usable")),
    )
