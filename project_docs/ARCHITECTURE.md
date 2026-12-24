# Architecture

One API process, one Streamlit app, one PostgreSQL database. No queue, no worker, no
microservice — the workload is a 132,758-row workbook and a 2,263-row training set.

```
        Streamlit  (frontend/)
            │  HTTP, via frontend/api_client.py
            ▼
        FastAPI  (backend/app/api/)        ← routers, schemas, token, limits
            │
   ┌────────┼────────────────────┐
   ▼        ▼                    ▼
 services  ml/ modules        database/
 (backend/  summary, eda,      models.py, session.py, deps.py
  app/      features, train,          │
  services) metrics, shap             ▼
            │                    PostgreSQL
            ▼                    (9 tables, 3 migrations)
      ml/artifacts/  ← the fitted pipeline, one .joblib per run
```

## Layers and what each may not do

| Layer | Where | Responsibility | May not |
|---|---|---|---|
| UI | `frontend/pages/` | six pages, widgets, charts | compute a metric, query the database, hold business rules |
| API client | `frontend/api_client.py` | an `ApiClient` with one method per endpoint; turns `{"error": ...}` into an `ApiError` and sends the token only on POST and PATCH | know about pandas or SQL |
| Routing | `backend/app/api/` | validate input, call a service, shape the response | contain ML code |
| Schemas | `backend/app/schemas/` | pydantic request and response models | hold logic |
| Services | `backend/app/services/` | the work: upload, train, classify, queue, export | know about HTTP |
| ML | `ml/` | dictionary, validation, features, training, metrics, SHAP | read a request, open a connection |
| Persistence | `backend/app/database/` | models, engine and session, the migration URL helper | hold business rules |
| Core | `backend/app/core/` | settings, errors, token, rate limiter, logging | import a router |

Every number the UI shows comes from a service call. Nothing is computed in a page, and no
metric is typed into a template.

**Where the boundary is weaker than the table implies:** `datasets.py`, `classifications.py`
and `exports.py` run their own `select()` queries in the router instead of calling a service.
There is no query module — the queries live in the routers and the services. The layer that
does hold cleanly is the services: none of them imports FastAPI.

## Request flow

**Upload:** `POST /api/v1/datasets/upload` → token check → rate limit → size check →
`analyse_upload` (validate, clean, summarise, EDA) → `store_upload` (dataset row, quality
report, denied records with a hashed group key, one scored investigation per record) →
`DatasetOut`.

**Train:** `POST /api/v1/models/train` → token check → load stored records → `ml/training`
(GroupKFold on the group hash, four algorithms, baseline) → the fitted pipeline written to
`ml/artifacts/<algorithm>-<dataset>-<seed>.joblib` → `model_versions` row carrying the path,
the sha256 and the feature schema, plus a `model_evaluations` row.

**Classify:** `POST /api/v1/classifications` → token check → load the approved model →
predict → SHAP contributions → `predictions` + `explanations` rows.

**Queue:** `GET /api/v1/investigations` → investigations ordered by `priority_score` →
`PATCH` appends to `investigation_events`.

**The queue is filled at upload:** `store_upload` creates one investigation per stored
denial record, scored from `config/priority.yaml`, so a denial is workable before any
model has run. The score is written once — changing the weights affects the next upload,
not the rows already queued.

## Module map

| Path | Contains |
|---|---|
| `ml/data/` | `dictionary.py` (column roles), `audit.py`, `validate.py`, `ingest.py` |
| `ml/analytics/` | `summary.py`, `eda.py` |
| `ml/preprocessing/` | `features.py` — the column transformer and pipeline |
| `ml/training/` | `train.py` — the four models and the grouped split |
| `ml/evaluation/` | `metrics.py` — macro-F1, per-class recall, confusion, baseline |
| `ml/explainability/` | `shap_explain.py` — global per class, local contributions |
| `backend/app/api/` | `datasets`, `analytics`, `models`, `classifications`, `investigations`, `exports` |
| `backend/app/services/` | `datasets`, `models`, `classify`, `queue`, `persistence`, `export` |
| `frontend/pages/` | Upload, Overview, Breakdowns, Model, Classify, Queue |
| `config/priority.yaml` | the queue weights and the category severity map |

## Runtime dependencies

| Process | What it needs |
|---|---|
| API | PostgreSQL, `ml/artifacts/`, fastapi, sqlalchemy, psycopg, pandas, numpy, openpyxl, scikit-learn, xgboost, shap, joblib, pyyaml, python-multipart, pydantic, pydantic-settings |
| UI | streamlit, `requests` |
| migrations | alembic, psycopg |

Classification is a request that loads the joblib pipeline and computes SHAP, so xgboost and
scikit-learn are needed at request time, not only while training.

The priority config and the artifact directory are both anchored to the module, so the API
runs from any working directory. A stored `artifact_path` is relative to the repository and
resolved the same way on load.

There is no MLflow dependency and no MLflow setting: no run is logged and no registry is
populated. Predictions are served from the artifact on disk.

`requests` is imported by `frontend/api_client.py` and is pinned in `requirements.txt`.

## Security posture in the architecture

| Control | Where |
|---|---|
| one shared token on writes | `core/security.py` |
| error shape, no traceback to the client; a 500 keeps its CORS headers through `CatchUnexpected` | `core/errors.py` |
| redaction filter on the root logger | `core/logging.py`, installed by the app lifespan at startup |
| CSV formula neutralising on export | `services/export.py` |
| settings validators that refuse an empty CORS list or a token under 16 characters | `core/settings.py` |
| no patient identifier column | `database/models.py` |
| rate limiter | `core/limits.py`, wired as a dependency on every write route — 5 writes a minute per token |

`create_app()` takes its origins from `CORS_ORIGINS` when none are passed, so the app that
uvicorn serves carries the configured list. The UI is a server-side Streamlit process and
does not depend on CORS; a browser client would.

A 500 from an unexpected exception used to arrive without CORS headers, because Starlette's
`ServerErrorMiddleware` sits outside `CORSMiddleware`. `CatchUnexpected` now handles it
inside the stack, so the error body and the headers both reach a browser.

## What was verified, and where

| Layer | How it was checked |
|---|---|
| schema, queries, migrations | SQLite in the tests, a generated DDL check in CI, and — on a local PostgreSQL 16.2 server — `alembic upgrade head` and `downgrade base`, then upload, train, approve, classify, queue, export end to end |
| over-long values | PostgreSQL rejects a 40-character `pos` with `value too long for type character varying(10)`; validation now returns 422 before the insert |
| API | `TestClient` and a real `uvicorn` process |
| Streamlit app | starts and serves under `streamlit run`; the six pages are exercised with Streamlit's `AppTest` in `frontend/tests/test_pages.py`, not viewed in a browser |
| Docker, compose, the live deployment | not run here — the owner runs them; `docs/DEPLOYMENT.md` has the steps |
