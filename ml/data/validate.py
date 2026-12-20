from dataclasses import dataclass, field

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


def validate(frame):
    missing = tuple(sorted(REQUIRED - set(frame.columns)))
    unknown = tuple(sorted(str(c) for c in frame.columns if c not in REQUIRED))
    if missing:
        raise ValidationError(f"missing required column(s): {', '.join(missing)}")
    if unknown:
        raise ValidationError(f"unexpected column(s): {', '.join(unknown)}")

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
