import json

from sqlalchemy import select

from app.core.errors import ApiError
from app.database.models import DenialRecord, Explanation, Prediction
from app.services.models import load_artifact, production_model
from ml.data.dictionary import usable_columns
from ml.explainability.shap_explain import local_contributions

BATCH_LIMIT = 500


def _frame(record):
    import pandas as pd

    return pd.DataFrame(
        [
            {
                "Payer Name": record.payer,
                "(Non)Facility": record.facility,
                "Medicare POS Number": record.pos,
                "Location Name": record.location,
                "Cpt Code": record.cpt_code,
                "CPT Modifier": record.cpt_modifier,
                "Units": record.units,
            }
        ]
    )[list(usable_columns())]


def _base_value(fitted, frame, class_index):
    # shap reports expected_value 0 for this xgboost model, so the identity
    # base + sum(contributions) = raw margin fails by exactly the model's base score.
    # Deriving the base from the margin keeps the explanation additively true, and the
    # difference is a property of the model, not a number invented here.
    from ml.explainability.shap_explain import local_contributions

    model = fitted["pipeline"].named_steps["model"]
    margin = float(model.predict(fitted["pipeline"].named_steps["prep"].transform(frame),
                                 output_margin=True)[0][class_index])
    contributions = local_contributions(fitted, frame, row=0, class_index=class_index)
    return round(margin - sum(item["contribution"] for item in contributions), 6)


def classify_one(session, record_id, model_version_id=None):
    record = session.get(DenialRecord, record_id)
    if record is None:
        raise ApiError(404, "not_found", f"denial record {record_id} does not exist")

    version = production_model(session) if model_version_id is None else None
    if version is None:
        from app.database.models import ModelVersion

        version = session.get(ModelVersion, model_version_id)
        if version is None:
            raise ApiError(404, "not_found", f"model {model_version_id} does not exist")
        if version.stage != "production":
            raise ApiError(
                409,
                "model_not_approved",
                f"model {version.id} is {version.stage}; approve it before classifying",
            )

    existing = session.scalar(
        select(Prediction).where(
            Prediction.model_version_id == version.id,
            Prediction.denial_record_id == record.id,
        )
    )
    if existing is not None:
        return existing

    fitted = load_artifact(version)
    frame = _frame(record)
    codes = fitted["pipeline"].predict(frame)
    label = fitted["classes"][int(codes[0])]
    class_index = list(fitted["classes"]).index(label)

    probabilities = fitted["pipeline"].predict_proba(frame)[0]
    score = float(probabilities[class_index])

    contributions = local_contributions(fitted, frame, row=0, class_index=class_index)
    prediction = Prediction(
        model_version_id=version.id,
        denial_record_id=record.id,
        predicted_category=label,
        score=round(score, 4),
    )
    session.add(prediction)
    session.flush()

    session.add(
        Explanation(
            prediction_id=prediction.id,
            contributions_json=json.dumps(contributions),
            base_value=_base_value(fitted, frame, class_index),
        )
    )
    session.commit()
    return prediction


def classify_batch(session, record_ids, model_version_id=None):
    if len(record_ids) > BATCH_LIMIT:
        raise ApiError(
            422, "batch_too_large", f"a batch is capped at {BATCH_LIMIT} records", "record_ids"
        )
    return [classify_one(session, record_id, model_version_id) for record_id in record_ids]


def explanation_for(session, prediction_id):
    prediction = session.get(Prediction, prediction_id)
    if prediction is None:
        raise ApiError(404, "not_found", f"prediction {prediction_id} does not exist")
    explanation = session.scalar(
        select(Explanation).where(Explanation.prediction_id == prediction_id)
    )
    if explanation is None:
        raise ApiError(404, "not_found", f"prediction {prediction_id} has no explanation")
    return prediction, explanation
