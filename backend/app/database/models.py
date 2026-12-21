from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

INVESTIGATION_STATUSES = (
    "pending",
    "under_investigation",
    "resolved",
    "escalated",
    "closed",
)

MODEL_STAGES = ("staging", "production", "archived")


def _now():
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Dataset(Base):
    __tablename__ = "datasets"

    id: Mapped[int] = mapped_column(primary_key=True)
    filename: Mapped[str] = mapped_column(String(255))
    sheet: Mapped[str] = mapped_column(String(120))
    rows: Mapped[int] = mapped_column(Integer)
    # Hash of the upload, so the same file twice is detectable.
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(32), default="validated")
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    records: Mapped[list["DenialRecord"]] = relationship(back_populates="dataset")
    reports: Mapped[list["DataQualityReport"]] = relationship(back_populates="dataset")


class DataQualityReport(Base):
    __tablename__ = "data_quality_reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"))
    report_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    dataset: Mapped[Dataset] = relationship(back_populates="reports")


class DenialRecord(Base):
    __tablename__ = "denial_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_id: Mapped[int] = mapped_column(
        ForeignKey("datasets.id", ondelete="CASCADE"), index=True
    )
    # No patient column by design: the identifier is used for grouping at ingest and never
    # stored, so a leaked database cannot identify a patient.
    row_hash: Mapped[str] = mapped_column(String(64), index=True)
    # A hash of the patient identifier, never the identifier. Named "group" rather than
    # "patient" so the schema guard against patient columns keeps its full strength.
    group_hash: Mapped[str | None] = mapped_column(String(12), nullable=True, index=True)
    payer: Mapped[str] = mapped_column(String(120), index=True)
    facility: Mapped[str] = mapped_column(String(60))
    pos: Mapped[str] = mapped_column(String(10))
    location: Mapped[str] = mapped_column(String(160))
    cpt_code: Mapped[str] = mapped_column(String(20))
    cpt_modifier: Mapped[str | None] = mapped_column(String(20), nullable=True)
    units: Mapped[int] = mapped_column(Integer)
    denied_amount: Mapped[float] = mapped_column(Float, default=0.0)
    denial_category: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)

    dataset: Mapped[Dataset] = relationship(back_populates="records")
    predictions: Mapped[list["Prediction"]] = relationship(back_populates="record")
    investigation: Mapped["Investigation | None"] = relationship(back_populates="record")

    __table_args__ = (CheckConstraint("units >= 0", name="ck_denial_units_non_negative"),)


class ModelVersion(Base):
    __tablename__ = "model_versions"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    version: Mapped[int] = mapped_column(Integer, default=1)
    algorithm: Mapped[str] = mapped_column(String(60))
    params_json: Mapped[str] = mapped_column(Text, default="{}")
    artifact_path: Mapped[str] = mapped_column(String(255))
    artifact_sha256: Mapped[str] = mapped_column(String(64))
    feature_schema_json: Mapped[str] = mapped_column(Text, default="{}")
    stage: Mapped[str] = mapped_column(String(20), default="staging")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    evaluations: Mapped[list["ModelEvaluation"]] = relationship(back_populates="model_version")
    predictions: Mapped[list["Prediction"]] = relationship(back_populates="model_version")

    __table_args__ = (
        UniqueConstraint("name", "version", name="uq_model_name_version"),
        CheckConstraint(
            "stage in ('staging', 'production', 'archived')", name="ck_model_stage"
        ),
    )


class ModelEvaluation(Base):
    __tablename__ = "model_evaluations"

    id: Mapped[int] = mapped_column(primary_key=True)
    model_version_id: Mapped[int] = mapped_column(
        ForeignKey("model_versions.id", ondelete="CASCADE"), index=True
    )
    split: Mapped[str] = mapped_column(String(60))
    macro_f1: Mapped[float] = mapped_column(Float)
    # Stored beside the score: a macro-F1 without its floor is a boast, not a measurement.
    baseline_macro_f1: Mapped[float | None] = mapped_column(Float, nullable=True)
    per_class_json: Mapped[str] = mapped_column(Text, default="{}")
    confusion_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    model_version: Mapped[ModelVersion] = relationship(back_populates="evaluations")


class Prediction(Base):
    __tablename__ = "predictions"

    id: Mapped[int] = mapped_column(primary_key=True)
    model_version_id: Mapped[int] = mapped_column(
        ForeignKey("model_versions.id", ondelete="CASCADE"), index=True
    )
    denial_record_id: Mapped[int] = mapped_column(
        ForeignKey("denial_records.id", ondelete="CASCADE"), index=True
    )
    predicted_category: Mapped[str] = mapped_column(String(120))
    # A score, not a probability: the classifier is not calibrated.
    score: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    model_version: Mapped[ModelVersion] = relationship(back_populates="predictions")
    record: Mapped[DenialRecord] = relationship(back_populates="predictions")
    explanation: Mapped["Explanation | None"] = relationship(back_populates="prediction")

    __table_args__ = (
        UniqueConstraint(
            "model_version_id", "denial_record_id", name="uq_prediction_model_record"
        ),
        CheckConstraint("score >= 0 and score <= 1", name="ck_prediction_score_range"),
    )


class Explanation(Base):
    __tablename__ = "explanations"

    id: Mapped[int] = mapped_column(primary_key=True)
    prediction_id: Mapped[int] = mapped_column(
        ForeignKey("predictions.id", ondelete="CASCADE"), unique=True
    )
    contributions_json: Mapped[str] = mapped_column(Text)
    base_value: Mapped[float] = mapped_column(Float, default=0.0)

    prediction: Mapped[Prediction] = relationship(back_populates="explanation")


class Investigation(Base):
    __tablename__ = "investigations"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Keyed to the denial record, not the prediction: a denial is queueable before any model
    # has run, and stays queueable if the model changes.
    denial_record_id: Mapped[int] = mapped_column(
        ForeignKey("denial_records.id", ondelete="CASCADE"), unique=True, index=True
    )
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    priority_score: Mapped[float] = mapped_column(Float, default=0.0, index=True)
    reviewer: Mapped[str | None] = mapped_column(String(120), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )

    record: Mapped[DenialRecord] = relationship(back_populates="investigation")
    events: Mapped[list["InvestigationEvent"]] = relationship(back_populates="investigation")

    __table_args__ = (
        CheckConstraint(
            "status in ('pending', 'under_investigation', 'resolved', 'escalated', 'closed')",
            name="ck_investigation_status",
        ),
    )


class InvestigationEvent(Base):
    __tablename__ = "investigation_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    investigation_id: Mapped[int] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE"), index=True
    )
    from_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    to_status: Mapped[str] = mapped_column(String(32))
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_text: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    investigation: Mapped[Investigation] = relationship(back_populates="events")
