from dataclasses import dataclass

# Roles are a judgement, so they are written here with a reason rather than inferred.
# The audit measures the facts; this file decides what each column is allowed to be.

USABLE = "usable"
TARGET = "target"
IDENTIFIER = "identifier"
EXCLUDED = "excluded"
LEAKAGE = "leakage"


@dataclass(frozen=True)
class Role:
    kind: str
    reason: str


ROLES = {
    "State": Role(EXCLUDED, "one distinct value in the whole file, so it carries no signal"),
    "Patient Number": Role(IDENTIFIER, "patient identifier; dropped at ingest and never persisted"),
    "Payer Name": Role(USABLE, "known before adjudication; the main business dimension"),
    "(Non)Facility": Role(USABLE, "billing facility type, known at submission"),
    "Medicare POS Number": Role(USABLE, "place of service, known at submission"),
    "Medicare POS Desc": Role(EXCLUDED, "text duplicate of Medicare POS Number"),
    "Location Name": Role(USABLE, "service location; the closest thing to a provider dimension"),
    "Cpt Code": Role(USABLE, "procedure code, known at submission"),
    "CPT Modifier": Role(USABLE, "modifier, known at submission"),
    "CPT Desc": Role(EXCLUDED, "AMA-licensed description text; cannot be redistributed"),
    "Transaction": Role(LEAKAGE, "ledger event recorded after adjudication"),
    "RARC": Role(LEAKAGE, "remittance advice code, issued after adjudication"),
    "CARC": Role(LEAKAGE, "claim adjustment reason code, issued after adjudication"),
    "Denial Category": Role(TARGET, "the label being classified"),
    "Charges": Role(EXCLUDED, "zero on every denied row, so it separates the label trivially"),
    "Denial Amount": Role(LEAKAGE, "the denial itself; using it would leak the label"),
    "Payments": Role(LEAKAGE, "post-adjudication payment amount"),
    "Adjustments": Role(LEAKAGE, "post-adjudication adjustment amount"),
    "Net Ar": Role(LEAKAGE, "post-adjudication accounts-receivable balance"),
    "Denial Count": Role(LEAKAGE, "derived from the denial, so it leaks the label"),
    "Units": Role(USABLE, "service units, known at submission"),
}


def usable_columns():
    return sorted(name for name, role in ROLES.items() if role.kind == USABLE)


def target_column():
    names = [name for name, role in ROLES.items() if role.kind == TARGET]
    if len(names) != 1:
        raise ValueError(f"expected exactly one target column, found {len(names)}")
    return names[0]
