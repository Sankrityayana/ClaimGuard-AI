from pathlib import Path

import yaml
from sqlalchemy import select

from app.core.errors import ApiError
from app.database.models import DenialRecord, Investigation, InvestigationEvent
from app.database.models import INVESTIGATION_STATUSES

CONFIG_PATH = Path("config/priority.yaml")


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


def ensure_investigation(session, record, config):
    # One investigation per denial record; created on first sight with its score.
    existing = session.scalar(
        select(Investigation).where(Investigation.denial_record_id == record.id)
    )
    if existing is not None:
        return existing
    investigation = Investigation(
        denial_record_id=record.id,
        status="pending",
        priority_score=priority_score(record, config),
    )
    session.add(investigation)
    session.commit()
    return investigation


def rescore_all(session, config):
    # Called after a config change, so the queue reflects the new weights.
    updated = 0
    for investigation in session.scalars(select(Investigation)):
        record = session.get(DenialRecord, investigation.denial_record_id)
        if record is None:
            continue
        investigation.priority_score = priority_score(record, config)
        updated += 1
    session.commit()
    return updated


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
