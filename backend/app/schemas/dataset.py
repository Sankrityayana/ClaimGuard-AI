from pydantic import BaseModel, Field


class DatasetOut(BaseModel):
    id: int
    filename: str
    sheet: str
    rows: int
    status: str
    # The hash is exposed so a client can tell whether it uploaded this file before.
    sha256: str = Field(description="hash of the uploaded file")


class DatasetList(BaseModel):
    items: list[DatasetOut]
    total: int
    limit: int
    offset: int


class QualityOut(BaseModel):
    dataset_id: int
    rows: int
    columns: int
    duplicates: int
    high_null: list[list] = []
    usable_features: list[str] = []
    dropped: list[str] = []
    summary: dict = {}
    eda: dict = {}


class OverviewOut(BaseModel):
    dataset_id: int
    rows: int
    denied: int
    denied_with_amount: int
    rate: float | None
    rate_by_amount: float | None
    by_payer: dict


class DenialRecordOut(BaseModel):
    id: int
    payer: str
    facility: str
    pos: str
    location: str
    cpt_code: str
    cpt_modifier: str | None
    units: int
    denied_amount: float
    denial_category: str | None
