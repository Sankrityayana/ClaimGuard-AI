# Database

PostgreSQL only. Nine tables, three migrations, SQLAlchemy 2.0 models in
`backend/app/database/models.py`, Alembic revisions in `backend/alembic/versions/`.

In a deployment the schema is created by `alembic upgrade head` and nothing else.
`session.create_all()` exists, but only the tests call it — on SQLite — so the migration
remains the one definition of the production schema.

## Tables

| Table | What one row is | Key columns |
|---|---|---|
| `datasets` | one uploaded workbook | `filename`, `sheet`, `rows`, `sha256`, `status` |
| `data_quality_reports` | the validation report for a dataset | `dataset_id`, `report_json` |
| `denial_records` | one denied line from a dataset | `dataset_id`, `payer`, `location`, `cpt_code`, `units`, `denied_amount`, `denial_category`, `group_hash` |
| `model_versions` | one trained artifact | `name`, `version`, `algorithm`, `artifact_sha256`, `stage` |
| `model_evaluations` | one evaluation of a model version | `model_version_id`, `split`, `macro_f1`, `baseline_macro_f1` |
| `predictions` | one classification of one record | `model_version_id`, `denial_record_id`, `predicted_category`, `score` |
| `explanations` | the SHAP contributions for one prediction | `prediction_id`, `contributions_json`, `base_value` |
| `investigations` | the queue entry for one record | `denial_record_id`, `status`, `priority_score`, `reviewer`, `notes` |
| `investigation_events` | one status change, append-only | `investigation_id`, `from_status`, `to_status`, `note`, `actor_text` |

## Relationships

```
datasets 1───N denial_records 1───1 investigations 1───N investigation_events
   │                  │
   │                  └───N predictions 1───1 explanations
   │                             │
   └───N data_quality_reports    │
                                 │
model_versions 1───N predictions │
       └───N model_evaluations   │
```

An investigation hangs off a `denial_records` row, not off a prediction: a denial can be
queued before any model has run, and stays queued when the model changes.

## Constraints

| Constraint | Table | Rule |
|---|---|---|
| `ck_denial_units_non_negative` | `denial_records` | `units >= 0` |
| `ck_model_stage` | `model_versions` | stage is one of `staging`, `production`, `archived` |
| `uq_model_name_version` | `model_versions` | one row per name and version |
| `ck_prediction_score_range` | `predictions` | `score >= 0 and score <= 1` |
| `uq_prediction_model_record` | `predictions` | one prediction per model version and record |
| `ck_investigation_status` | `investigations` | status is one of `pending`, `under_investigation`, `resolved`, `escalated`, `closed` |
| unique `prediction_id` | `explanations` | one explanation per prediction |
| unique `denial_record_id` | `investigations` | one queue entry per record |

Every foreign key is `ON DELETE CASCADE`, so removing a dataset removes its records, and
nothing is left orphaned.

## Indexes

| Index | Why |
|---|---|
| `datasets.sha256` | recognises a re-uploaded file |
| `denial_records.dataset_id`, `.payer`, `.denial_category`, `.row_hash`, `.group_hash` | the filters the API and the training split use |
| `model_evaluations.model_version_id` | metrics lookup |
| `predictions.model_version_id`, `.denial_record_id` | list by model, list by record |
| `investigations.denial_record_id`, `.status`, `.priority_score` | the queue is ordered by score and filtered by status |
| `investigation_events.investigation_id` | the trail for one investigation |

## Migrations

| Revision | What it adds |
|---|---|
| `0001` | all nine tables, constraints and indexes |
| `0002` | `model_evaluations.baseline_macro_f1` — the floor stored beside the score |
| `0003` | `denial_records.group_hash` — the hashed patient key used to group the split |

```bash
python -m alembic -c backend/alembic.ini upgrade head
python -m alembic -c backend/alembic.ini current      # expect 0003
```

Alembic reads `DATABASE_URL_DIRECT` and falls back to `DATABASE_URL` when it is absent; the
application reads `DATABASE_URL` only. On a pooled host the migration goes to the direct
connection on 5432 and the app uses the pooler.

Both come from the environment or from a `.env` in the repository root — alembic loads that
file itself, since it runs without the app. With neither set, alembic migrates the local
sqlite default and says so on stderr.

## What is deliberately absent

| Absent | Why |
|---|---|
| a patient identifier column | the identifier is hashed at ingest for grouping and the identifier itself is never stored |
| a `charges` column | it is zero on every denied row, so it carries nothing on the modelling set |
| a `claims` table | the workbook is a transaction ledger; there is no claim id to key it on |
| a date column on `denial_records` | the source file has no dates, so no trend or aging can be computed |
| a `users` table | there is no authentication; `reviewer` is free text and `SECURITY.md` says the trail is not trustworthy |
| a `probability` column on `predictions` | the column is `score` because the classifier is not calibrated |
