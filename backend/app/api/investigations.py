from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.security import rate_limit, require_token
from app.database.deps import get_session
from app.schemas.model import InvestigationOut, InvestigationUpdate
from app.services import queue as service

router = APIRouter(prefix="/api/v1/investigations", tags=["investigations"])


def _out(investigation):
    return InvestigationOut(
        id=investigation.id,
        denial_record_id=investigation.denial_record_id,
        status=investigation.status,
        priority_score=investigation.priority_score,
        reviewer=investigation.reviewer,
        notes=investigation.notes,
    )


@router.get("", response_model=list[InvestigationOut])
def list_investigations(
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    session: Session = Depends(get_session),
):
    return [_out(row) for row in service.list_queue(session, status=status, limit=limit)]


@router.patch(
    "/{investigation_id}",
    response_model=InvestigationOut,
    dependencies=[Depends(require_token), Depends(rate_limit)],
)
def update(
    investigation_id: int,
    payload: InvestigationUpdate,
    session: Session = Depends(get_session),
):
    row = service.update_status(
        session, investigation_id, payload.status, payload.note, payload.reviewer
    )
    return _out(row)
