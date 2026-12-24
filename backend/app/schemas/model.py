from pydantic import BaseModel, ConfigDict


class ModelOut(BaseModel):
    id: int
    name: str
    version: int
    algorithm: str
    stage: str
    artifact_sha256: str


class MetricsOut(BaseModel):
    model_id: int
    split: str
    macro_f1: float
    baseline_macro_f1: float | None = None
    per_class: dict
    confusion: list[list[int]]


class TrainIn(BaseModel):
    # Unknown fields are refused: a typo in a client should not be silently ignored.
    model_config = ConfigDict(extra="forbid")

    dataset_id: int
    algorithm: str = "xgboost"
    seed: int = 7


class ClassifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    record_id: int
    model_version_id: int | None = None


class BatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    record_ids: list[int]
    model_version_id: int | None = None


class PredictionOut(BaseModel):
    id: int
    model_version_id: int
    denial_record_id: int
    predicted_category: str
    # A score, not a calibrated probability.
    score: float


class ExplanationOut(BaseModel):
    prediction_id: int
    predicted_category: str
    score: float
    base_value: float
    contributions: list[dict]


class InvestigationOut(BaseModel):
    id: int
    denial_record_id: int
    status: str
    priority_score: float
    reviewer: str | None
    notes: str | None


class InvestigationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    note: str | None = None
    reviewer: str | None = None
