# Model card — denial category classifier

**Written before training.** The expected range below was recorded on 20 December 2026, before
any model was fitted, so it cannot be adjusted to match whatever came out.

---

## What the model does

Assigns one of 15 denial categories to a denied claim line, from seven pre-adjudication
columns: payer, facility type, place of service, location, CPT code, modifier and units.

## What it cannot tell you

| Limit | Why |
|---|---|
| It cannot say whether a claim **will be denied** | the file is a ledger with no claim id and no dates, and every denied row has `Charges == 0`, so a denial is an accounting convention, not a prediction target |
| It cannot predict the **denial amount** | the amount is recorded after adjudication |
| It cannot say **why** a denial happened | `CARC` and `RARC` are 98% empty; the category is the only recorded reason, and it is the label |
| It cannot compare **providers** | there is no provider field; location is the closest dimension |
| It cannot show a **trend** | there are no dates |

## Result, measured after the fact

| Measure | Value |
|---|---|
| Macro-F1, approved model (XGBoost) | **0.270** |
| Majority-class baseline | 0.031 |
| Gap | +0.239 |
| Split | GroupKFold(5) on a hashed patient key |
| Rows | 2,263 labelled denials, 15 categories |

The expected range below was 0.30–0.55. The result is **0.270, below it**, and that miss stays
on the record rather than being rounded into the range.

Measured on the path the app takes — training from the stored records, grouped on the hashed
patient id — the four candidates score: forest **0.296**, xgboost **0.270**, logistic 0.220,
tree 0.114. Run directly on the workbook frame (`train_all` on the labelled rows, groups as
the raw patient number) the same pipeline gives forest 0.285, xgboost 0.285. The two paths
differ only in the group label, which changes the fold assignment by about 0.015.

## Expected performance, recorded in advance

2,263 labelled rows, 15 categories, 7 coarse features, three payers, no dates.

| Measure | Expected |
|---|---|
| Macro-F1 | **0.30 – 0.55** |
| Majority-class baseline | around 0.03, because the commonest category is 693 of 2,263 |
| Any model beating the baseline | likely |
| Rare categories (under 60 rows) | poor recall, expected |

If a model lands outside this range, the difference is reported rather than explained away.

## Features, and what was excluded

| Used | Excluded | Why excluded |
|---|---|---|
| Payer Name | Denial Amount, Denial Count | derived from the label |
| (Non)Facility | RARC, CARC | issued after adjudication |
| Medicare POS Number | Payments, Adjustments, Net Ar | post-adjudication |
| Location Name | Transaction | post-adjudication ledger event |
| Cpt Code | Charges | zero on every denied row |
| CPT Modifier | Patient Number | identifier; used only to group the split |
| Units | CPT Desc, State, Medicare POS Desc | licensed text, constant, duplicate |

## Which model is approved, and why

On the app path the forest scores higher than XGBoost (0.296 against 0.270), and **XGBoost is
still the approved model**, for a measured reason rather than a preference:
`shap.TreeExplainer` fails its additivity check on the RandomForest in this shap/sklearn
combination, so the forest's explanations cannot be verified as exact. XGBoost explains 200
rows in 0.3 seconds with additivity holding.

An unexplainable model is not approvable in a project whose fourth module is explainability.

A forest trained during integration confirmed this: `POST /classifications` returned
`ExplainError: RandomForestClassifier cannot be explained exactly` until an XGBoost model was
approved. The refusal is enforced, not advisory.

## How it is evaluated

- **Grouped cross-validation** on the hashed patient id, so no patient appears in both
  training and test. A random split would inflate every metric.
- **Macro-F1 as the primary measure**, because the classes are unbalanced and accuracy would
  reward the commonest category.
- **The majority-class baseline in the same table**, so a weak model cannot look respectable.
- Fixed seed, `n_jobs=1`, so a second run reproduces the first.

## Reproducing it

```bash
python -c "
from ml.data.ingest import ingest
from ml.training.train import train_all
frame, _ = ingest('datasets/raw/Denials-RevCycleReady.xlsx')
print(train_all(frame, seed=7, folds=5))
"
```

## Known weaknesses

- 2,263 rows cannot support deep tuning; the grid stays small on purpose.
- Classes with fewer than 60 rows will have unreliable per-class scores, and the report says
  so beside each one.
- The features are administrative, not clinical. Two claims with identical payer and CPT can
  carry different denial categories for reasons this file does not record.
