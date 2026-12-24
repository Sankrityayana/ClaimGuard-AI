from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.security import rate_limit, require_token
from app.database.deps import get_session
from app.schemas.model import MetricsOut, ModelOut, TrainIn
from app.services import models as service

router = APIRouter(prefix="/api/v1/models", tags=["models"])


def _out(version):
    return ModelOut(
        id=version.id,
        name=version.name,
        version=version.version,
        algorithm=version.algorithm,
        stage=version.stage,
        artifact_sha256=version.artifact_sha256,
    )


@router.post(
    "/train",
    response_model=ModelOut,
    dependencies=[Depends(require_token), Depends(rate_limit)],
)
def train(payload: TrainIn, session: Session = Depends(get_session)):
    version, _results = service.train(
        session, payload.dataset_id, algorithm=payload.algorithm, seed=payload.seed
    )
    return _out(version)


@router.get("", response_model=list[ModelOut])
def list_models(session: Session = Depends(get_session)):
    return [_out(version) for version in service.list_versions(session)]


@router.get("/{model_id}/metrics", response_model=MetricsOut)
def metrics(model_id: int, session: Session = Depends(get_session)):
    version, evaluation = service.metrics_for(session, model_id)
    import json

    return MetricsOut(
        model_id=version.id,
        split=evaluation.split,
        macro_f1=evaluation.macro_f1,
        baseline_macro_f1=evaluation.baseline_macro_f1,
        per_class=json.loads(evaluation.per_class_json),
        confusion=json.loads(evaluation.confusion_json),
    )


@router.post(
    "/{model_id}/approve",
    response_model=ModelOut,
    dependencies=[Depends(require_token), Depends(rate_limit)],
)
def approve(model_id: int, session: Session = Depends(get_session)):
    return _out(service.approve(session, model_id))
