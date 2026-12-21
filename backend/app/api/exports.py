from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.deps import get_session
from app.database.models import DenialRecord, Investigation
from app.services.export import to_csv

router = APIRouter(prefix="/api/v1/exports", tags=["exports"])

DENIAL_COLUMNS = (
    "id",
    "payer",
    "facility",
    "pos",
    "location",
    "cpt_code",
    "cpt_modifier",
    "units",
    "denied_amount",
    "denial_category",
)
QUEUE_COLUMNS = ("id", "denial_record_id", "status", "priority_score", "reviewer", "notes")


def _csv_response(body, filename):
    return Response(
        content=body,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/denials")
def export_denials(
    dataset_id: int = Query(...),
    limit: int = Query(default=500, ge=1, le=5000),
    session: Session = Depends(get_session),
):
    rows = session.scalars(
        select(DenialRecord).where(DenialRecord.dataset_id == dataset_id).limit(limit)
    )
    body = to_csv(
        [{column: getattr(row, column) for column in DENIAL_COLUMNS} for row in rows],
        DENIAL_COLUMNS,
    )
    return _csv_response(body, "denials.csv")


@router.get("/investigations")
def export_investigations(
    limit: int = Query(default=500, ge=1, le=5000),
    session: Session = Depends(get_session),
):
    rows = session.scalars(
        select(Investigation).order_by(Investigation.priority_score.desc()).limit(limit)
    )
    body = to_csv(
        [{column: getattr(row, column) for column in QUEUE_COLUMNS} for row in rows],
        QUEUE_COLUMNS,
    )
    return _csv_response(body, "investigations.csv")
