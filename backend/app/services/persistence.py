import hashlib
import json
import math

from sqlalchemy import delete, func, select

from app.core.errors import ApiError
from app.database.models import (
    DataQualityReport,
    Dataset,
    DenialRecord,
    Investigation,
    Prediction,
)
from app.services import queue
from ml.data.dictionary import target_column

# Only denied lines are stored. The full ledger is 132k rows of analytics that the summary
# already captures; the queue and the classifier need the denials, not the ledger.


def _text(value):
    # pandas gives NaN for a blank cell and str(NaN) is "nan", so a missing modifier was
    # being stored as the word. Blank means NULL.
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    text = str(value).strip()
    return text or None


def file_hash(content):
    return hashlib.sha256(content).hexdigest()


def find_by_hash(session, sha256):
    return session.scalar(select(Dataset).where(Dataset.sha256 == sha256))


def _replace_stale(session, dataset):
    # The patient identifier is never stored, so records written before the group key existed
    # cannot be repaired in place. Replacing the dataset is the only route, and it is safe
    # only while nothing has been predicted from it.
    predicted = session.scalar(
        select(func.count())
        .select_from(Prediction)
        .join(DenialRecord, Prediction.denial_record_id == DenialRecord.id)
        .where(DenialRecord.dataset_id == dataset.id)
    )
    if predicted:
        raise ApiError(
            409,
            "duplicate_upload",
            f"dataset {dataset.id} has predictions; it cannot be replaced",
        )
    session.execute(
        delete(Investigation).where(
            Investigation.denial_record_id.in_(
                select(DenialRecord.id).where(DenialRecord.dataset_id == dataset.id)
            )
        )
    )
    session.execute(
        delete(Prediction).where(
            Prediction.denial_record_id.in_(
                select(DenialRecord.id).where(DenialRecord.dataset_id == dataset.id)
            )
        )
    )
    session.execute(delete(DenialRecord).where(DenialRecord.dataset_id == dataset.id))
    session.execute(delete(DataQualityReport).where(DataQualityReport.dataset_id == dataset.id))
    session.delete(dataset)
    session.flush()


def _needs_replace(session, dataset):
    # Written by a build before the group key existed, or before a blank cell became NULL:
    # re-uploading the same file repairs the row instead of answering 409 forever.
    conditions = (DenialRecord.group_hash.is_(None), DenialRecord.cpt_modifier == "nan")
    for condition in conditions:
        found = session.scalar(
            select(func.count())
            .select_from(DenialRecord)
            .where(DenialRecord.dataset_id == dataset.id, condition)
        )
        if found:
            return True
    return False


def _queue_missing(session, dataset):
    # A dataset written before the queue was wired has records and no investigations; the
    # queue is filled here so a re-upload repairs it rather than answering 409.
    records = list(
        session.scalars(
            select(DenialRecord).where(
                DenialRecord.dataset_id == dataset.id,
                ~DenialRecord.id.in_(select(Investigation.denial_record_id)),
            )
        )
    )
    if not records:
        return 0
    config = queue.load_config()
    for record in records:
        session.add(queue.new_investigation(record, config))
    session.commit()
    return len(records)


def store_upload(session, filename, sheet, content, report, summary, eda, denied_rows):
    sha256 = file_hash(content)
    existing = find_by_hash(session, sha256)
    if existing is not None:
        if _needs_replace(session, existing):
            # Raises 409 when predictions exist: a dataset a prediction points at is not
            # replaced, however stale it is.
            _replace_stale(session, existing)
        elif _queue_missing(session, existing):
            return existing
        else:
            raise ApiError(
                409,
                "duplicate_upload",
                f"this file was already uploaded as dataset {existing.id}",
            )

    dataset = Dataset(filename=filename, sheet=sheet, rows=report["rows"], sha256=sha256)
    session.add(dataset)
    session.flush()

    session.add(
        DataQualityReport(
            dataset_id=dataset.id,
            report_json=json.dumps({"quality": report, "summary": summary, "eda": eda}),
        )
    )

    records = []
    for row in denied_rows:
        records.append(
            DenialRecord(
                dataset_id=dataset.id,
                row_hash=hashlib.sha256(
                    f"{row['Payer Name']}|{row['Cpt Code']}|{row['Units']}".encode()
                ).hexdigest(),
                group_hash=hashlib.sha256(
                    str(row["Patient Number"]).encode()
                ).hexdigest()[:12],
                payer=str(row["Payer Name"]),
                facility=str(row["(Non)Facility"]),
                pos=str(row["Medicare POS Number"]),
                location=str(row["Location Name"]),
                cpt_code=str(row["Cpt Code"]),
                cpt_modifier=_text(row["CPT Modifier"]),
                units=int(row["Units"]),
                denied_amount=float(row["Denial Amount"]),
                denial_category=_text(row[target_column()]),
            )
        )

    session.add_all(records)
    session.flush()
    # The queue is filled at ingest: a denial is workable before any model exists.
    config = queue.load_config()
    for record in records:
        session.add(queue.new_investigation(record, config))
    session.commit()
    return dataset


def stored_report(session, dataset_id):
    dataset = session.get(Dataset, dataset_id)
    if dataset is None:
        raise ApiError(404, "not_found", f"dataset {dataset_id} does not exist")
    report = session.scalar(
        select(DataQualityReport).where(DataQualityReport.dataset_id == dataset_id)
    )
    if report is None:
        raise ApiError(404, "not_found", f"dataset {dataset_id} has no quality report")
    return dataset, json.loads(report.report_json)
