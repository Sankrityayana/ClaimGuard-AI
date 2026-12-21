import hashlib
import json
from pathlib import Path

import joblib
from sqlalchemy import select

from app.core.errors import ApiError
from app.database.models import Dataset, ModelEvaluation, ModelVersion
from ml.training.train import train_all

ARTIFACT_DIR = Path("ml/artifacts")
SOURCE_DIR = Path("datasets/raw")


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def train(session, dataset_id, algorithm="xgboost", seed=7, artifact_dir=None, source_dir=None):
    # Resolved at call time, not bound as defaults: a default freezes the value at import and
    # cannot be redirected by a test or a different deployment layout.
    artifact_dir = ARTIFACT_DIR if artifact_dir is None else artifact_dir
    source_dir = SOURCE_DIR if source_dir is None else source_dir
    # Training needs the file name and sheet, nothing from the quality report.
    dataset = session.get(Dataset, dataset_id)
    if dataset is None:
        raise ApiError(404, "not_found", f"dataset {dataset_id} does not exist")
    if algorithm not in {"logistic", "tree", "forest", "xgboost"}:
        raise ApiError(422, "invalid_algorithm", f"unknown algorithm {algorithm!r}", "algorithm")

    from ml.data.ingest import ingest

    source = Path(source_dir) / dataset.filename
    if not source.exists():
        raise ApiError(
            409,
            "source_missing",
            "the original workbook is not on disk; uploads are validated but not retained",
        )

    frame, _report = ingest(source, dataset.sheet)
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
        artifact_path=str(path),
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
    if not path.exists():
        raise ApiError(409, "artifact_missing", f"artifact for model {version.id} is not on disk")
    if _sha256(path) != version.artifact_sha256:
        raise ApiError(
            409, "artifact_mismatch", f"artifact for model {version.id} does not match its hash"
        )
    return joblib.load(path)
