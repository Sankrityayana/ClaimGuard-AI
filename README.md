# ClaimGuard AI

Denial analytics and category classification for a revenue-cycle team. Upload a Denials
workbook, read where denials concentrate, train a classifier that labels a denied line with
its denial category, and work the resulting queue.

**Live demo:** https://claim-guard-ai.streamlit.app — the API behind it is https://claimguard-ai-8xlt.onrender.com. Both run on free tiers, so the first load may take 30 seconds.

---

## What it does

| Page | What you get |
|---|---|
| Upload | validates a workbook, stores the denied lines, reports what the data can and cannot support |
| Overview | the denial rate under two definitions, side by side |
| Breakdowns | payer, location, place of service, denial category |
| Model | trains four algorithms, shows macro-F1 beside the majority baseline, approves one |
| Classify | a category for one denial record, with the contributions behind it |
| Queue | investigations ordered by priority, status changes with an append-only trail |

## The numbers

| Measure | Value |
|---|---|
| Rows in the source workbook | 132,758 |
| Denied lines | 2,263 (1.70%) |
| Denied by amount | 2,189 (1.65%) |
| Majority-class baseline, macro-F1 | 0.031 |
| Approved model, macro-F1 | **0.270** |
| Split | GroupKFold on a hashed patient key, so no patient is in two folds |

The classifier clears the floor by 0.239 macro-F1 and is still weak. Run the same pipeline
directly on the workbook frame (`train_all` on the labelled rows) and it scores 0.285 — the
app trains from stored records whose group key is the hashed patient id, which changes the
fold assignment. Seven administrative
features explain a category only partly, and the strongest association in the file is 0.113
Cramér's V. That is the result; it is not dressed up.

## What this cannot do

- **Predict whether a claim will be denied.** The workbook is a ledger with no claim id and
  no dates, and every denied row has `Charges == 0`, so a denial is an accounting convention
  rather than something to predict.
- **Predict the denial amount.** The amount is recorded after adjudication.
- **Say why a denial happened.** `CARC` and `RARC` are 98% empty. The category is the only
  recorded reason, and it is the label.
- **Compare providers.** There is no provider field; location is the closest dimension.
- **Show a trend.** There are no dates anywhere in the file.

## Run it

Requires Python 3.12 and a PostgreSQL database.

```bash
pip install -r requirements-dev.txt

export DATABASE_URL='postgresql+psycopg://user:pass@host:5432/db?sslmode=require'
export DATABASE_URL_DIRECT='postgresql+psycopg://user:pass@host:5432/db?sslmode=require'
export API_TOKEN="$(openssl rand -hex 24)"
export CORS_ORIGINS='["http://localhost:8501"]'

python -m alembic -c backend/alembic.ini upgrade head
python -m uvicorn app.main:app --app-dir backend --reload
```

In a second terminal:

```bash
export API_BASE_URL='http://localhost:8000'
export API_TOKEN='<the same token>'
python -m streamlit run frontend/app.py
```

With Docker instead:

```bash
cp .env.example .env    # fill in the three values
docker compose up --build
```

The four variables can live in a `.env` in the repository root instead of being exported —
the app and alembic both read that file.

`DATABASE_URL_DIRECT` is used only by Alembic. On a pooled host such as Supabase, migrations
go to the direct connection on port 5432 and the application uses the pooler on 6543.

## Tests

```bash
python -m pytest                     # 286 tests
python -m pycodestyle backend ml frontend scripts
python -m pyflakes backend ml frontend scripts
```

## Layout

```
backend/app/       API, services, database models, Alembic
ml/                ingest, audit, analytics, training, explainability
frontend/          Streamlit app and pages
config/            priority.yaml — queue weights, editable without code
project_docs/      dataset audit, data dictionary, model card
docs/              security and deployment notes
```

## Documentation

- `project_docs/DATASET_AUDIT.md` — what the workbook actually contains
- `project_docs/data_dictionary.json` — every column and why it is used or dropped
- `project_docs/MODEL_CARD.md` — expected performance, recorded before the first run
- `docs/SECURITY.md` — what the token protects and what it does not
- `docs/DEPLOYMENT.md` — hosts, secrets, and the cold-start delay

## Licence and data

The source workbook is not in this repository and never will be: it contains payer and
location data. `datasets/sample/synthetic_sample.xlsx` is generated, 2,000 rows, for tests.
CPT descriptions are licensed by the AMA and are not redistributed here.
