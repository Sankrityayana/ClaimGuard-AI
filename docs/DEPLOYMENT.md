# Deployment

Two hosts, because Streamlit Cloud runs one Streamlit app and the API is a separate service.

| Piece | Host | Why |
|---|---|---|
| Database | Supabase (PostgreSQL) | managed Postgres, free tier |
| API | a Docker host that runs a web service | FastAPI is not a Streamlit app |
| UI | Streamlit Community Cloud | builds from the repository |

## 1 — Database

Create the Supabase project, then copy two connection strings from **Connect**:

| Variable | Connection | Port |
|---|---|---|
| `DATABASE_URL_DIRECT` | direct | 5432 |
| `DATABASE_URL` | transaction pooler | 6543 |

Prefix both with `postgresql+psycopg://` and append `?sslmode=require`. They can go in the
environment or in a `.env` in the repository root — alembic reads that file too, not only the
app. Then:

```bash
python -m alembic -c backend/alembic.ini upgrade head
python -m alembic -c backend/alembic.ini current   # expect 0003 (head)
```

## 2 — API

Build from the `Dockerfile`. Set three variables in the host's dashboard:

```
DATABASE_URL      the pooler URL
API_TOKEN         openssl rand -hex 24
CORS_ORIGINS      ["https://<your-streamlit-app>.streamlit.app"]
```

The image runs as a non-root user and exposes `/health`. Artifacts live in `/app/ml/artifacts`
and are lost on redeploy unless the host provides a volume — retraining is 30 seconds, so
that is acceptable for a demo and worth knowing.

## 3 — UI

Point Streamlit Cloud at this repository, main file `frontend/app.py`, and put these in the
app's **Settings → Secrets** — Streamlit Cloud exposes them as `st.secrets`, not as
environment variables, and `frontend/api_client.py` reads both:

```toml
API_BASE_URL = "https://<your-api-host>"
API_TOKEN = "the same token"
```

## 4 — The cold start

Free API hosts sleep. The first request after idle takes about 30 seconds while the service
wakes, and the UI's client gives up at 60 for reads and 300 for upload and training.

So the README says: **first load may take 30 seconds**. A visitor who is not told will
assume it is broken.

## What is verified where

| Verified in this repository | Verified by the person deploying |
|---|---|
| migrations applied on PostgreSQL 16.2 locally — up and back down | the same upgrade on Supabase, through the pooler with `sslmode=require` |
| upload, train, classify, queue and export against that local PostgreSQL | the same flow on the hosted database |
| the app starts under `uvicorn` and the UI under `streamlit run` | the deployed URLs answer |
| the Dockerfile's shape, by reading it | that the image builds and runs |

The Docker image has never been built here: no daemon was available.
