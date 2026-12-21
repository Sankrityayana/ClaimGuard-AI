import hashlib
import json

from sqlalchemy import select

from app.core.errors import ApiError
from app.database.models import DataQualityReport, Dataset, DenialRecord
from ml.data.dictionary import target_column

# Only denied lines are stored. The full ledger is 132k rows of analytics that the summary
# already captures; the queue and the classifier need the denials, not the ledger.


def file_hash(content):
    return hashlib.sha256(content).hexdigest()


def find_by_hash(session, sha256):
    return session.scalar(select(Dataset).where(Dataset.sha256 == sha256))


def store_upload(session, filename, sheet, content, report, summary, eda, denied_rows):
    sha256 = file_hash(content)
    existing = find_by_hash(session, sha256)
    if existing is not None:
        raise ApiError(
            409, "duplicate_upload", f"this file was already uploaded as dataset {existing.id}"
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

    for row in denied_rows:
        session.add(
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
                cpt_modifier=None if row["CPT Modifier"] is None else str(row["CPT Modifier"]),
                units=int(row["Units"]),
                denied_amount=float(row["Denial Amount"]),
                denial_category=None if row[target_column()] is None else str(row[target_column()]),
            )
        )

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
