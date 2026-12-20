from ml.data.audit import load_sheet, normalise
from ml.data.dictionary import ROLES, target_column, usable_columns
from ml.data.validate import validate

# Columns kept for analytics: the denial itself is the measure, so the amount, the count
# and the label are needed there even though two of them are leakage for modelling.
ANALYTICS_EXTRA = ("Denial Amount", "Denial Count", "Denial Category")


def ingest(path, sheet="Flat Data"):
    # One entry point: read, validate, and return the report beside the frame.
    frame = load_sheet(path, sheet)
    # Blanks arrive as a space; without this the label column looks fully populated.
    frame[target_column()] = normalise(frame[target_column()])
    report = validate(frame)
    return frame, report


def modelling_frame(frame):
    # Usable features plus the label, and only rows that carry a label. Patient Number
    # and every post-adjudication column are gone by construction, not by convention.
    keep = usable_columns() + [target_column()]
    labelled = frame[frame[target_column()].notna()]
    return labelled[keep].reset_index(drop=True)


def analytics_frame(frame):
    # Every row, because a denial rate needs the denominator.
    keep = usable_columns() + list(ANALYTICS_EXTRA)
    return frame[keep].reset_index(drop=True)


def dropped_columns():
    # Named so a report can say what was removed and why, rather than leaving it implicit.
    return sorted(name for name, role in ROLES.items() if role.kind in ("identifier", "excluded"))
