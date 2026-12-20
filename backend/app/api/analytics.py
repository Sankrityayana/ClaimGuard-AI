from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.database.deps import get_session
from app.schemas.dataset import OverviewOut
from app.services.persistence import stored_report

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])

DIMENSIONS = {
    "payer": "payers",
    "location": "locations",
    "pos": "pos",
    "category": "categories",
}


@router.get("/overview", response_model=OverviewOut)
def overview(dataset_id: int = Query(...), session: Session = Depends(get_session)):
    dataset, stored = stored_report(session, dataset_id)
    summary = stored["summary"]
    return OverviewOut(
        dataset_id=dataset.id,
        rows=summary["rows"],
        denied=summary["denied"],
        denied_with_amount=summary["denied_with_amount"],
        rate=summary["rate"],
        rate_by_amount=summary["rate_by_amount"],
        by_payer=summary["by_payer"],
    )


@router.get("/denials")
def denials(
    dataset_id: int = Query(...),
    dimension: str = Query(default="payer"),
    session: Session = Depends(get_session),
):
    # One endpoint with a dimension parameter, so the three breakdown pages share a contract.
    if dimension not in DIMENSIONS:
        raise ApiError(
            422, "invalid_dimension", f"dimension must be one of {sorted(DIMENSIONS)}", "dimension"
        )
    _, stored = stored_report(session, dataset_id)
    return {"dimension": dimension, "items": stored["eda"][DIMENSIONS[dimension]]}
