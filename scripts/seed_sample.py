import argparse
import random
import sys
from pathlib import Path

import pandas as pd

# The script lives outside the package, so the repo root must be importable first.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ml.data.dictionary import ROLES  # noqa: E402

PAYERS = ["Medicare", "Commercial", "Medicaid"]
PAYER_WEIGHTS = [0.6, 0.32, 0.08]
FACILITIES = ["Facility", "Non-Facility"]
POS = [f"{n:02d}" for n in range(1, 10)]
LOCATIONS = [f"Site {n}" for n in range(1, 10)]
# Synthetic codes only: real CPT codes and descriptions are licensed.
CPT_CODES = [f"9{n:04d}" for n in range(1, 41)]
MODIFIERS = [None, "25"]
CATEGORIES = [
    "Information Required",
    "Benefit Coverage",
    "Contractual",
    "Bundled",
    "Reimbursement Adj.",
    "Other",
]
CATEGORY_WEIGHTS = [0.31, 0.25, 0.10, 0.09, 0.07, 0.18]
TRANSACTIONS = ["invoice", "payment insurance", "contractual/differential w/o", "bill"]


def build(rows=2000, seed=7):
    rng = random.Random(seed)
    records = []
    for index in range(rows):
        # Roughly one row in twelve carries a denial, so the sample exercises both paths.
        denied = rng.random() < 0.08
        category = rng.choices(CATEGORIES, CATEGORY_WEIGHTS)[0] if denied else None
        charges = 0 if denied else round(rng.uniform(20, 900), 2)
        records.append(
            {
                "State": "KA",
                "Patient Number": f"SYN{index // 3:05d}",
                "Payer Name": rng.choices(PAYERS, PAYER_WEIGHTS)[0],
                "(Non)Facility": rng.choice(FACILITIES),
                "Medicare POS Number": rng.choice(POS),
                "Medicare POS Desc": f"Place {rng.choice(POS)}",
                "Location Name": rng.choice(LOCATIONS),
                "Cpt Code": rng.choice(CPT_CODES),
                "CPT Modifier": rng.choice(MODIFIERS),
                "CPT Desc": "synthetic description",
                "Transaction": rng.choice(TRANSACTIONS),
                "RARC": None,
                "CARC": None,
                "Denial Category": category,
                "Charges": charges,
                "Denial Amount": round(rng.uniform(10, 400), 2) if denied else 0.0,
                "Payments": 0.0,
                "Adjustments": 0.0,
                "Net Ar": charges,
                "Denial Count": 1 if denied else 0,
                "Units": rng.randint(1, 10),
            }
        )
    return pd.DataFrame(records)[list(ROLES)]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Write a synthetic sample workbook.")
    parser.add_argument("--rows", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out", default="datasets/sample/synthetic_sample.xlsx")
    args = parser.parse_args(argv)

    frame = build(rows=args.rows, seed=args.seed)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    frame.to_excel(args.out, sheet_name="Flat Data", index=False)
    print(f"{len(frame):,} rows written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
