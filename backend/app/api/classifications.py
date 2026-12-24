import json

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import rate_limit, require_token
from app.database.deps import get_session
from app.database.models import Prediction
from app.schemas.model import BatchIn, ClassifyIn, ExplanationOut, PredictionOut
from app.services import classify as service

router = APIRouter(prefix="/api/v1/classifications", tags=["classifications"])


def _out(prediction):
    return PredictionOut(
        id=prediction.id,
        model_version_id=prediction.model_version_id,
        denial_record_id=prediction.denial_record_id,
        predicted_category=prediction.predicted_category,
        score=prediction.score,
    )


@router.post(
    "",
    response_model=PredictionOut,
    dependencies=[Depends(require_token), Depends(rate_limit)],
)
def classify(payload: ClassifyIn, session: Session = Depends(get_session)):
    return _out(service.classify_one(session, payload.record_id, payload.model_version_id))


@router.post(
    "/batch",
    response_model=list[PredictionOut],
    dependencies=[Depends(require_token), Depends(rate_limit)],
)
def classify_batch(payload: BatchIn, session: Session = Depends(get_session)):
    rows = service.classify_batch(session, payload.record_ids, payload.model_version_id)
    return [_out(row) for row in rows]


@router.get("", response_model=list[PredictionOut])
def list_predictions(
    model_version_id: int | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    session: Session = Depends(get_session),
):
    query = select(Prediction).order_by(Prediction.id).limit(limit)
    if model_version_id is not None:
        query = query.where(Prediction.model_version_id == model_version_id)
    return [_out(row) for row in session.scalars(query)]


@router.get("/{prediction_id}/explanation", response_model=ExplanationOut)
def explanation(prediction_id: int, session: Session = Depends(get_session)):
    prediction, record = service.explanation_for(session, prediction_id)
    return ExplanationOut(
        prediction_id=prediction.id,
        predicted_category=prediction.predicted_category,
        score=prediction.score,
        base_value=record.base_value,
        contributions=json.loads(record.contributions_json),
    )
