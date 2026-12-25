# API

FastAPI, served from `backend/app/main.py`, routers under `backend/app/api/`. Eighteen
routes under `/api/v1` plus `/health`. Interactive docs at `/docs`.

## Conventions

| Rule | Detail |
|---|---|
| Auth | `Authorization: Bearer <API_TOKEN>` on every write: upload, train, approve, classify, batch classify, status change. Reads are open. The token is a gate, not an identity |
| Error shape | `{"error": {"code", "message", "field"}}` for every error the application raises. FastAPI's own request validation (422) and unknown routes (404) keep their default `{"detail": ...}` shape — see below |
| Pagination | `limit` on `/datasets`, `/records`, `/classifications`, `/investigations` and both exports — default 50 except `/records` 200 and the exports 500; cap 500 except the exports 5000. `/datasets` also takes `offset`. `/models` returns every version unpaginated |
| Upload limit | 50 MB per file, `xlsx` or `csv`; above that a 413. File name ≤ 255 and sheet ≤ 120 characters |
| Batch limit | 500 record ids per call; above that a 422 `batch_too_large` |
| Rate limit | 5 writes per minute per token on every write — upload, train, approve, classify, batch, status change; in-process; the sixth gets a 429 |
| Scores | a classification `score`, not a calibrated probability |
| No PHI | no patient field exists to return |

## Routes

### Datasets

| Method | Path | Auth | Purpose |
|---|---|---|---|
| POST | `/api/v1/datasets/upload` | token, rate-limited | multipart `file`, optional `sheet` (default `Flat Data`); validates, stores the denied lines and one scored investigation per record, returns the dataset |
| GET | `/api/v1/datasets` | — | list datasets, `limit` 1..500, `offset` |
| GET | `/api/v1/datasets/{dataset_id}/quality` | — | the stored validation report: rows, columns, duplicates, high-null columns, summary and EDA |
| GET | `/api/v1/datasets/{dataset_id}/records` | — | the stored denial records, `limit` default 200, max 500 |

### Analytics

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/api/v1/analytics/overview` | — | `dataset_id` required; rows, denials, denial rate under both definitions, per-payer split |
| GET | `/api/v1/analytics/denials` | — | `dataset_id` required, `dimension` optional; breakdown by payer, location, place of service or category |

### Models

| Method | Path | Auth | Purpose |
|---|---|---|---|
| POST | `/api/v1/models/train` | token, rate-limited | `{"dataset_id", "algorithm" = "xgboost", "seed" = 7}`; trains on the stored records and returns the version |
| GET | `/api/v1/models` | — | list model versions with stage and artifact hash |
| POST | `/api/v1/models/{model_id}/approve` | token, rate-limited | move a version to `production`; the previous one becomes `archived` |
| GET | `/api/v1/models/{model_id}/metrics` | — | stored evaluation: split, macro-F1, the baseline, per-class, confusion |

### Classifications

| Method | Path | Auth | Purpose |
|---|---|---|---|
| POST | `/api/v1/classifications` | token, rate-limited | `{"record_id", "model_version_id"?}`; returns the predicted category, score and stores an explanation |
| POST | `/api/v1/classifications/batch` | token, rate-limited | `{"record_ids", "model_version_id"?}`; up to 500 ids |
| GET | `/api/v1/classifications` | — | stored predictions, filter by `model_version_id`, `limit` |
| GET | `/api/v1/classifications/{prediction_id}/explanation` | — | base value and signed contributions for one prediction |

### Records, queue and exports

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/api/v1/denial-records/{record_id}` | — | one stored denial record |
| GET | `/api/v1/investigations` | — | the queue, ordered by priority score, filter by `status`, `limit` |
| PATCH | `/api/v1/investigations/{investigation_id}` | token, rate-limited | `{"status", "note"?, "reviewer"?}`; appends an `investigation_events` row |
| GET | `/api/v1/exports/denials` | — | CSV of denial records for a dataset, `limit` max 5000 |
| GET | `/api/v1/exports/investigations` | — | CSV of the queue, `limit` max 5000 |
| GET | `/health` | — | `{"status": "ok"}` |

## Error codes

Every code raised by the application, with its status. Asserted against the source by
`test_api_doc_lists_every_error_code`.

| Status | Code | When |
|---|---|---|
| 401 | `unauthorized` | missing or wrong token on a write |
| 404 | `not_found` | dataset, record, model, prediction, investigation, quality report or evaluation does not exist |
| 409 | `artifact_missing` | a model version exists but its artifact is not on disk |
| 409 | `artifact_mismatch` | the artifact on disk does not match the recorded sha256 |
| 409 | `duplicate_upload` | the same file was uploaded before, or the dataset already has predictions. A re-upload of a dataset left incomplete by an older build repairs it and returns 200 |
| 409 | `missing_group_hash` | records predate the group key, so the split cannot be grouped |
| 409 | `model_not_approved` | classification asked for a version that is not in `production` |
| 409 | `no_production_model` | no model is approved yet |
| 409 | `not_enough_labelled_rows` | too few labelled rows to train |
| 409 | `one_class_only` | the dataset has a single denial category, so it cannot be split |
| 413 | `file_too_large` | the upload exceeds 50 MB |
| 429 | `rate_limited` | more than 5 writes a minute |
| 422 | `batch_too_large` | more than 500 record ids |
| 422 | `invalid_algorithm` | an algorithm outside the four supported |
| 422 | `invalid_dataset` | the file could not be parsed, the sheet is missing, a column is missing or unexpected, or a value is not storable — text in a numeric column, fractional or negative Units, a missing Denial Amount, a string longer than its column; the message names the column and row |
| 422 | `invalid_dimension` | a breakdown dimension outside the four supported |
| 422 | `invalid_status` | an investigation status outside the five allowed |
| 500 | `internal_error` | unexpected failure; the message carries the exception type only |

## Two error shapes, not one

| Raised by | Shape | Example |
|---|---|---|
| the application — `ApiError` and unexpected exceptions | `{"error": {"code", "message", "field"}}` | `401 {"error": {"code": "unauthorized", "message": "a valid API token is required", "field": null}}` |
| FastAPI itself — request validation, unknown route | `{"detail": ...}` | `422 {"detail": [{"type": "int_parsing", "loc": ["query", "limit"], ...}]}` |

A client has to handle both. A misconfigured server never serves a request at all: the
settings validators refuse an empty CORS list or a token under 16 characters at boot.

## What the API does not expose

Raw model internals — coefficients, trees, the fitted pipeline — are never returned.
An explanation is the contribution list and the base value. There is no endpoint that
dumps a whole dataset, and no route that returns a patient field, because none is stored.
