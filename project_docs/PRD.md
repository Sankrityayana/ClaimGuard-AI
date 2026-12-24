# Product requirements

## The problem

A hospital's revenue-cycle team works from a claim-denial ledger: which lines were denied,
by which payer, for which procedure, at which location. Every denied line is money delayed
or written off, and the team cannot work them all equally.

The team needs three answers: where denials concentrate, what category a denied line falls
into, and which denials to open first.

## Who uses it

| User | What they do |
|---|---|
| Revenue-cycle analyst | uploads the workbook, reads denial rates by payer, location and category, exports a CSV |
| Billing team lead | works the investigation queue, changes a status, leaves a note |
| ML engineer | trains the four candidates, reads macro-F1 against the baseline, approves one version |

## The data, and what it decides

The source workbook is a ledger of 132,758 rows and 21 columns: 2,263 rows carry a denial
category (1.70%), 2,189 carry a non-zero denied amount (1.65%), three payers, nine
locations, and no dates, no claim id, no provider field.

| Objective from the brief | What this project delivers | Why it is limited that way |
|---|---|---|
| Denial analysis | denial rate under two definitions, by payer, location, place of service and category | there are no dates, so no trend |
| Denial classification | a classifier on the 2,263 labelled denied lines, over the 15 categories present in the data | 2,263 rows over seven administrative features |
| Pattern identification | concentration, with a denominator on every rate | association, not cause |
| Explainability | SHAP global per class and per prediction | the features are coarse, so the attribution is coarse |
| Investigation prioritisation | one queue entry per stored denial, scored from `config/priority.yaml` at upload | priority is a rule, not a model confidence |

**What the data cannot support, and the project says so on the first screen:** predicting
whether a claim will be denied (no claim id, no dates, and every denied row has
`Charges == 0`), predicting the denial amount, stating the reason for a denial (CARC and RARC
are 98% empty), comparing providers (no such field), or showing a trend.

## Acceptance

| Area | Criterion | Where it is proven |
|---|---|---|
| Ingestion | a valid workbook is accepted; a missing or unexpected column is refused by name | `backend/tests/test_api_datasets.py` (through the API), `backend/tests/test_datasets_service.py` (the column checks) |
| Validation | whitespace-only cells counted as missing; duplicates counted on the whole row; values checked against the column limits the database enforces | `ml/tests/test_ingest.py` |
| Processing | the same workbook produces the same dictionary bytes twice | `ml/tests/test_audit.py` |
| Analytics | 2,263 denials in 132,758 rows (1.70%); 2,189 with an amount (1.65%); per-payer split reconciles | `ml/tests/test_summary.py` |
| Associations | every association reported with its value; the strongest is Cramér's V 0.113 | `ml/tests/test_eda.py` |
| ML | macro-F1 0.270 on the app path (0.285 on the workbook frame) against a 0.031 majority baseline; no patient in two folds | `ml/tests/test_training.py` |
| Explainability | contributions cover every feature and are signed (`ml/tests/test_explain.py`); they are additive with the model margin (`backend/tests/test_services_models.py`); unseen categories reported (`ml/tests/test_training.py`) | three test files |
| Database | nine tables, five-value status constraint, one prediction per model and record | `backend/tests/test_database.py`, `test_migration_ddl.py` |
| API | 18 routes plus `/health`, pagination caps, token on writes, and two error shapes — the application's `{"error": …}` and FastAPI's `{"detail": …}` | `backend/tests/test_api_datasets.py`, `test_services_models.py`, `test_docs_and_deploy.py` |
| Security | CSV formula neutralising and log redaction (`test_hardening.py`), upload cap (`test_api_datasets.py`), artifact hash check (`test_services_models.py`), rate limit and startup refusal (`test_wiring.py`) | four test files |
| Queue | one investigation per stored denial, scored from the config, updatable with a trail | `backend/tests/test_wiring.py` |
| UI | the six pages render against a mocked API; the "no dataset yet" empty state exists in `frontend/ui.py` but no test covers it | `frontend/tests/test_pages.py` |
| Suite | 345 tests pass on a clean checkout at this commit; CI green | `python -m pytest` |

## Non-goals

No LLM or chatbot, no agent framework, no claim submission, no claim correction, no medical
advice, no authentication, no Kubernetes, no microservices, no distributed training.

## What is not done

| Open | Who |
|---|---|
| the live demo URL — README still says "not deployed yet" | the owner: Supabase, a Docker host, Streamlit Cloud, per `docs/DEPLOYMENT.md` |
| PostgreSQL 16.2 run — migrations up and down, upload, train, classify, queue, export | verified locally; still to run against the hosted database |
| MLflow tracking and registry — not implemented, no code and no setting | a later step |

## Definition of done

Clone, `pip install -r requirements-dev.txt`, set the three environment variables, run
`alembic upgrade head`, start the API and the app: a workbook uploads, the numbers appear,
a model trains and is approved, a denial record is classified with its contributions, and
the queue holds investigations that change status with a trail.
