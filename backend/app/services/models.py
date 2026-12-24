import hashlib
import json
from pathlib import Path

import joblib
import pandas as pd
from sqlalchemy import select

from app.core.errors import ApiError
from app.database.models import Dataset, DenialRecord, ModelEvaluation, ModelVersion
from ml.data.dictionary import target_column
from ml.training.train import train_all

# Anchored to the repository, not the working directory: an artifact path stored as
# "ml/artifacts/x.joblib" has to resolve the same way from any directory.
REPO_ROOT = Path(__file__).resolve().parents[3]
ARTIFACT_DIR = REPO_ROOT / "ml" / "artifacts"


def _stored_path(path):
    # Relative when it lives in the repository so the row survives a different checkout
    # location; absolute only when a caller redirected the directory.
    try:
        return Path(path).resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return str(path)


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def training_frame(session, dataset_id):
    # The stored denial records are the training data: re-reading the 18 MB workbook would
    # mean keeping a file the upload path deliberately does not retain.
    rows = session.scalars(
        select(DenialRecord).where(
            DenialRecord.dataset_id == dataset_id, DenialRecord.denial_category.is_not(None)
        )
    ).all()
    missing = [row for row in rows if not row.group_hash]
    if missing:
        # Falling back to another key would silently change the split, and the model card
        # promises a patient-grouped split. Refuse instead of training something else.
        raise ApiError(
            409,
            "missing_group_hash",
            f"{len(missing)} of {len(rows)} records predate the group key; re-upload the "
            "dataset so training can group by patient",
        )
    return pd.DataFrame(
        [
            {
                # Named "Patient Number" because the training split groups on that column;
                # the value is the stored hash, not an identifier.
                "Patient Number": row.group_hash,
                "Payer Name": row.payer,
                "(Non)Facility": row.facility,
                "Medicare POS Number": row.pos,
                "Location Name": row.location,
                "Cpt Code": row.cpt_code,
                "CPT Modifier": row.cpt_modifier,
                "Units": row.units,
                target_column(): row.denial_category,
            }
            for row in rows
        ]
    )


def train(session, dataset_id, algorithm="xgboost", seed=7, artifact_dir=None):
    # Resolved at call time, not bound as a default: a default freezes the value at import
    # and cannot be redirected by a test or a different deployment layout.
    artifact_dir = ARTIFACT_DIR if artifact_dir is None else artifact_dir
    # Training needs the file name and sheet, nothing from the quality report.
    dataset = session.get(Dataset, dataset_id)
    if dataset is None:
        raise ApiError(404, "not_found", f"dataset {dataset_id} does not exist")
    if algorithm not in {"logistic", "tree", "forest", "xgboost"}:
        raise ApiError(422, "invalid_algorithm", f"unknown algorithm {algorithm!r}", "algorithm")

    frame = training_frame(session, dataset_id)
    if len(frame) < 50:
        raise ApiError(
            409,
            "not_enough_labelled_rows",
            f"dataset {dataset_id} has {len(frame)} labelled rows; at least 50 are needed",
        )
    # A single class cannot be split or scored: sklearn raises inside the fold loop and the
    # caller would see a 500 instead of being told what is wrong with the dataset.
    if frame[target_column()].nunique() < 2:
        raise ApiError(
            409,
            "one_class_only",
            f"dataset {dataset_id} has one denial category; at least two are needed to train",
        )
    results = train_all(frame, seed=seed)
    chosen = results["models"][algorithm]

    # The fitted pipeline is the artifact, so inference cannot drift from training.
    from ml.training.train import fit_final

    fitted = fit_final(frame, algorithm, seed=seed)
    artifact_dir.mkdir(parents=True, exist_ok=True)
    path = artifact_dir / f"{algorithm}-{dataset_id}-{seed}.joblib"
    joblib.dump(fitted, path)

    version = session.scalar(
        select(ModelVersion).where(ModelVersion.name == "denial-classifier").order_by(
            ModelVersion.version.desc()
        )
    )
    next_version = 1 if version is None else version.version + 1

    record = ModelVersion(
        name="denial-classifier",
        version=next_version,
        algorithm=algorithm,
        params_json=json.dumps({"seed": seed, "folds": results["folds"]}),
        artifact_path=_stored_path(path),
        artifact_sha256=_sha256(path),
        feature_schema_json=json.dumps(results["features"]),
    )
    session.add(record)
    session.flush()

    session.add(
        ModelEvaluation(
            model_version_id=record.id,
            split=f"GroupKFold({results['folds']}) on hashed patient",
            macro_f1=chosen["mean_macro_f1"],
            baseline_macro_f1=results["baseline"]["macro_f1"],
            per_class_json=json.dumps(chosen["last_fold"]["per_class_recall"]),
            confusion_json=json.dumps(chosen["last_fold"]["confusion"]),
        )
    )
    session.commit()
    return record, results


def list_versions(session):
    return list(session.scalars(select(ModelVersion).order_by(ModelVersion.id)))


def metrics_for(session, model_id):
    version = session.get(ModelVersion, model_id)
    if version is None:
        raise ApiError(404, "not_found", f"model {model_id} does not exist")
    evaluation = session.scalar(
        select(ModelEvaluation)
        .where(ModelEvaluation.model_version_id == model_id)
        .order_by(ModelEvaluation.id.desc())
    )
    if evaluation is None:
        raise ApiError(404, "not_found", f"model {model_id} has no evaluation")
    return version, evaluation


def approve(session, model_id):
    version = session.get(ModelVersion, model_id)
    if version is None:
        raise ApiError(404, "not_found", f"model {model_id} does not exist")
    for other in session.scalars(select(ModelVersion).where(ModelVersion.stage == "production")):
        other.stage = "archived"
    version.stage = "production"
    session.commit()
    return version


def production_model(session):
    version = session.scalar(select(ModelVersion).where(ModelVersion.stage == "production"))
    if version is None:
        raise ApiError(
            409,
            "no_production_model",
            "no model is approved; train one and approve it before classifying",
        )
    return version


def load_artifact(version):
    path = Path(version.artifact_path)
    if not path.is_absolute():
        path = REPO_ROOT / path
    if not path.exists():
        raise ApiError(409, "artifact_missing", f"artifact for model {version.id} is not on disk")
    if _sha256(path) != version.artifact_sha256:
        raise ApiError(
            409, "artifact_mismatch", f"artifact for model {version.id} does not match its hash"
        )
    return joblib.load(path)
