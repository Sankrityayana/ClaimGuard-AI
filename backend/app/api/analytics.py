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

# Every dimension returns the same keys. "rate" means a denial rate for three of them and a
# share of denials for category, so "measure" says which — one shape, no ambiguity.
MEASURES = {
    "payer": "denial rate",
    "location": "denial rate",
    "pos": "denial rate",
    "category": "share of denials",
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
    raw = stored["eda"][DIMENSIONS[dimension]]
    if dimension == "category":
        items = [
            {
                "value": row["category"],
                "count": row["denials"],
                "rate": row["share"],
            }
            for row in raw
        ]
    else:
        items = [
            {
                "value": row["value"],
                "count": row["denied"],
                "rate": row["rate"],
            }
            for row in raw
        ]
    return {"dimension": dimension, "measure": MEASURES[dimension], "items": items}
