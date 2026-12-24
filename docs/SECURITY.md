# Security notes

Short, and specific about what is not protected.

## The token

Every write requires `Authorization: Bearer <API_TOKEN>`: upload, train, approve, classify,
and status changes. Reads are open.

That is a gate, not an identity. There are no users, no sessions and no roles: anyone with
the token is indistinguishable from anyone else who has it. It keeps anonymous writes out of
a public demo and nothing more. Do not describe it as authentication.

The token must be at least 16 characters; the app refuses to start otherwise.

## What is stored

| Stored | Not stored |
|---|---|
| payer, facility, place of service, location, CPT code and modifier, units | patient identifiers |
| denied amount, denial category | charges |
| a 12-character hash of the patient identifier, used only to group the train/test split | the identifier itself, in any form |
| model artifacts, evaluations, predictions, explanations | the uploaded workbook |

The workbook is parsed in memory and not retained. That is why a dataset whose records
predate the group key cannot be repaired in place — the identifier needed to recompute it is
gone by design.

## Logging

`core/logging.py` holds a redaction filter that replaces registered values, CPT-like codes
(`9\d{4}`) and `SYN`-prefixed identifiers. It is installed on the root logger by the app
lifespan at startup, so a logger created later is filtered too. The application writes no
log records of its own; the request log comes from uvicorn and is not filtered.

It is a safety net, not a guarantee. The rule is still: do not log a row.

## Exports

CSV cells beginning with `=`, `+`, `-`, `@`, tab or carriage return are prefixed with an
apostrophe, so a spreadsheet treats them as text rather than a formula.

## Dependencies

`pip-audit --local` runs in CI on every push. It has already caught a real one:
`python-multipart 0.0.20` carried six CVEs and parsed every upload.

One advisory is ignored, with the reason in the workflow: `pillow` `CVE-2026-137940`.
Pillow arrives through streamlit, has no fixed release yet, and nothing in this project
imports it — the upload path accepts `.xlsx` and `.csv` only.

## Known gaps

- Rate limiting is in-process and per token: 5 writes a minute on every write route. It
  resets on restart and is not shared between workers.
- No audit log of who read what. Reads are unauthenticated by design.
- The demo runs on free tiers that sleep; that is availability, not security, but it is
  written down so nobody mistakes a cold start for an outage.
- A re-saved workbook has different bytes, so the duplicate check will not recognise it.
