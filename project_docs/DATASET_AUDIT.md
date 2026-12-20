# Dataset audit — Denials-RevCycleReady.xlsx

**Fidelity:** produced by `scripts/audit.py` against the real workbook on 20 December 2026.
The workbook is not in this repository. The figures below are the output of that run.

---

## What the file is

| | |
|---|---|
| Sheets | 9 |
| Usable sheet | `Flat Data` — 132,758 rows × 21 columns |
| Other sheets | `Definitions` (25 rows of glossary), `GPCIs`, `RVU19`, `Sheet16`, `Sheet16 (3)`, `GCR`, `Denial Rate`, `Review` — reference tables or duplicates |
| Grain | one row per ledger transaction, not per claim |
| Claim identifier | **none** |
| Dates | **none** |

The grain matters more than anything else here. A single claim appears as several rows —
an invoice line, a payment line, an adjustment line — and there is no key to join them.

## Column roles

Roles are a judgement and are declared in `ml/data/dictionary.py`, each with a reason. The
audit measures the facts; the roles decide what may be used.

| Role | Columns | Why |
|---|---|---|
| **usable** (7) | Payer Name, (Non)Facility, Medicare POS Number, Location Name, Cpt Code, CPT Modifier, Units | known at submission |
| **target** (1) | Denial Category | the label being classified |
| **identifier** (1) | Patient Number | dropped at ingest, never persisted |
| **excluded** (4) | State, Medicare POS Desc, CPT Desc, Charges | constant, duplicate, licensed text, or degenerate |
| **leakage** (8) | Transaction, RARC, CARC, Denial Amount, Payments, Adjustments, Net Ar, Denial Count | created after adjudication |

## Measured facts

| Column | Null % | Distinct | Note |
|---|---|---|---|
| Payer Name | 0.0 | 3 | Medicare, Commercial, Medicaid |
| (Non)Facility | 0.0 | 2 | |
| Medicare POS Number | 0.0 | 9 | |
| Location Name | 0.0 | 9 | the only location dimension; no provider field exists |
| Cpt Code | 0.0 | 983 | |
| CPT Modifier | 73.9 | 2 | mostly absent |
| Units | 0.0 | 29 | |
| Denial Category | **98.3** | 15 | 2,263 rows labelled, 130,495 blank — stored as a single space, not NaN |
| Patient Number | 0.0 | 9,497 | identifier, dropped |
| RARC | 98.6 | 91 | present only on denied rows |
| CARC | 98.3 | 57 | present only on denied rows |
| Charges | 0.0 | 630 | zero on every denied row |
| State | 0.0 | 1 | constant |

## Two findings that decided the project

**1. Every denied row has `Charges == 0`, and no charged row is denied.**

```
              Denial Amount > 0
Charges > 0   False        True
False         111,673      2,189
True           18,896          0
```

A binary model on this label would learn an accounting convention and score near-perfectly.
That is why pre-submission denial prediction is not built.

**2. Denial Category is blank on 98.3% of rows** — 2,263 labelled across 15 distinct values,
the largest holding 693. Classification is therefore possible but exploratory.

**3. The blanks are a single space, not `NaN`.** `isna()` reports zero missing labels, so any
filter written on `notna()` silently keeps all 132,758 rows. `ml/data/audit.normalise` treats a
whitespace-only cell as missing, and both the dictionary and the ingest path use it.

## What the audit enforces

The script fails, naming the column, when:

- the file contains a column with no declared role
- a role names a column the file does not contain
- the requested sheet does not exist

That is the guard against silent drift between the data and the dictionary.

## Reproducing it

```bash
python scripts/audit.py --list-sheets datasets/raw/Denials-RevCycleReady.xlsx
python scripts/audit.py datasets/raw/Denials-RevCycleReady.xlsx \
    --sheet "Flat Data" --out project_docs/data_dictionary.json
```

Two runs produce byte-identical JSON. Verified.
