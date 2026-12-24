from fastapi import APIRouter, Depends, File, Query, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.core.security import rate_limit, require_token
from app.database.deps import get_session
from app.database.models import Dataset, DenialRecord
from app.schemas.dataset import DatasetList, DatasetOut, DenialRecordOut, QualityOut
from app.services.datasets import UploadError, analyse_upload
from app.services.persistence import store_upload, stored_report

router = APIRouter(prefix="/api/v1", tags=["datasets"])

MAX_UPLOAD_BYTES = 50 * 1024 * 1024


@router.post(
    "/datasets/upload",
    response_model=DatasetOut,
    dependencies=[Depends(require_token), Depends(rate_limit)],
)
def upload_dataset(
    file: UploadFile = File(...),
    sheet: str = Query(default="Flat Data"),
    session: Session = Depends(get_session),
):
    # The columns are VARCHAR(255) and VARCHAR(120); refusing here beats a database error.
    if len(file.filename or "") > 255:
        raise ApiError(422, "invalid_dataset", "the file name is longer than 255 characters")
    if len(sheet) > 120:
        raise ApiError(422, "invalid_dataset", "the sheet name is longer than 120 characters")

    content = file.file.read()
    if len(content) > MAX_UPLOAD_BYTES:
        raise ApiError(413, "file_too_large", "the upload exceeds the 50 MB limit")

    try:
        result = analyse_upload(file.filename or "upload.xlsx", content, sheet=sheet)
    except UploadError as exc:
        raise ApiError(422, "invalid_dataset", str(exc)) from exc

    denied = result["frame"][result["frame"]["Denial Count"] > 0]
    dataset = store_upload(
        session,
        filename=file.filename or "upload.xlsx",
        sheet=sheet,
        content=content,
        report=result["report"],
        summary=result["summary"],
        eda=result["eda"],
        denied_rows=denied.to_dict("records"),
    )
    return DatasetOut(
        id=dataset.id,
        filename=dataset.filename,
        sheet=dataset.sheet,
        rows=dataset.rows,
        status=dataset.status,
        sha256=dataset.sha256,
    )


@router.get("/datasets", response_model=DatasetList)
def list_datasets(
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_session),
):
    total = session.scalar(select(func.count()).select_from(Dataset)) or 0
    rows = session.scalars(select(Dataset).order_by(Dataset.id).limit(limit).offset(offset))
    items = [
        DatasetOut(
            id=row.id,
            filename=row.filename,
            sheet=row.sheet,
            rows=row.rows,
            status=row.status,
            sha256=row.sha256,
        )
        for row in rows
    ]
    return DatasetList(items=items, total=total, limit=limit, offset=offset)


@router.get("/datasets/{dataset_id}/quality", response_model=QualityOut)
def dataset_quality(dataset_id: int, session: Session = Depends(get_session)):
    dataset, stored = stored_report(session, dataset_id)
    quality = stored["quality"]
    return QualityOut(
        dataset_id=dataset.id,
        rows=quality["rows"],
        columns=quality["columns"],
        duplicates=quality["duplicates"],
        high_null=[list(item) for item in quality["high_null"]],
        usable_features=quality["usable_features"],
        dropped=quality["dropped"],
        summary=stored["summary"],
        eda=stored["eda"],
    )


@router.get("/datasets/{dataset_id}/records")
def dataset_records(
    dataset_id: int,
    limit: int = Query(default=200, ge=1, le=500),
    session: Session = Depends(get_session),
):
    # The UI needs real ids: asking a person to type a primary key produced three failed
    # attempts in a row during integration.
    rows = session.scalars(
        select(DenialRecord)
        .where(DenialRecord.dataset_id == dataset_id)
        .order_by(DenialRecord.id)
        .limit(limit)
    )
    return [
        {
            "id": row.id,
            "payer": row.payer,
            "cpt_code": row.cpt_code,
            "denial_category": row.denial_category,
            "denied_amount": row.denied_amount,
        }
        for row in rows
    ]


@router.get("/denial-records/{record_id}", response_model=DenialRecordOut)
def denial_record(record_id: int, session: Session = Depends(get_session)):
    record = session.get(DenialRecord, record_id)
    if record is None:
        raise ApiError(404, "not_found", f"denial record {record_id} does not exist")
    return DenialRecordOut(
        id=record.id,
        payer=record.payer,
        facility=record.facility,
        pos=record.pos,
        location=record.location,
        cpt_code=record.cpt_code,
        cpt_modifier=record.cpt_modifier,
        units=record.units,
        denied_amount=record.denied_amount,
        denial_category=record.denial_category,
    )
