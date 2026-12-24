from pathlib import Path

import yaml
from sqlalchemy import select

from app.core.errors import ApiError
from app.database.models import Investigation, InvestigationEvent
from app.database.models import INVESTIGATION_STATUSES

# Resolved from this file, not the working directory: the upload path calls load_config(),
# and a server started from another directory would otherwise fail with a 500.
CONFIG_PATH = Path(__file__).resolve().parents[3] / "config" / "priority.yaml"


def load_config(path=CONFIG_PATH):
    with open(path) as handle:
        return yaml.safe_load(handle)


def priority_score(record, config):
    # Three inputs, each normalised to 0..1, then weighted. The weights live in the config
    # file so a reviewer can change the queue without a code change.
    weights = config["weights"]
    severity = config["severity"].get(record.denial_category or "Other", 0.3)
    payer = config["payer"].get(record.payer, 0.5)
    # Amount is capped at 1000 and scaled, so one huge denial cannot dominate the queue.
    amount = min(float(record.denied_amount or 0.0), 1000.0) / 1000.0
    score = (
        weights["amount_percentile"] * amount
        + weights["category_severity"] * severity
        + weights["payer"] * payer
    )
    return round(score, 4)


def new_investigation(record, config):
    # The row itself, uncommitted, so a bulk insert can add many in one transaction.
    return Investigation(
        denial_record_id=record.id,
        status="pending",
        priority_score=priority_score(record, config),
    )


def list_queue(session, status=None, limit=50, offset=0):
    query = select(Investigation).order_by(Investigation.priority_score.desc(), Investigation.id)
    if status is not None:
        query = query.where(Investigation.status == status)
    rows = list(session.scalars(query.limit(limit).offset(offset)))
    return rows


def update_status(session, investigation_id, status, note=None, reviewer=None):
    investigation = session.get(Investigation, investigation_id)
    if investigation is None:
        raise ApiError(404, "not_found", f"investigation {investigation_id} does not exist")
    if status not in INVESTIGATION_STATUSES:
        raise ApiError(
            422,
            "invalid_status",
            f"status must be one of {list(INVESTIGATION_STATUSES)}",
            "status",
        )

    previous = investigation.status
    investigation.status = status
    if reviewer is not None:
        investigation.reviewer = reviewer
    if note is not None:
        investigation.notes = note
    # Append-only: the trail records what changed, not just the current value.
    session.add(
        InvestigationEvent(
            investigation_id=investigation.id,
            from_status=previous,
            to_status=status,
            note=note,
            actor_text=reviewer,
        )
    )
    session.commit()
    return investigation
