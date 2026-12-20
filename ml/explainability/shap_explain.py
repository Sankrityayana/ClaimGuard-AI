import numpy as np
import shap

from ml.data.dictionary import target_column
from ml.preprocessing.features import CATEGORICAL, NUMERIC


class ExplainError(Exception):
    # Raised when the model is not one SHAP can explain exactly.
    pass


def _parts(fitted):
    prep = fitted["pipeline"].named_steps["prep"]
    model = fitted["pipeline"].named_steps["model"]
    return prep, model


def feature_names(fitted):
    # One-hot columns come back as "Payer Name_Medicare"; the prefix is the real feature.
    prep, _ = _parts(fitted)
    encoded = list(prep.named_transformers_["cat"].get_feature_names_out(list(CATEGORICAL)))
    names = []
    for column in encoded:
        matched = next((name for name in CATEGORICAL if column.startswith(f"{name}_")), None)
        names.append(matched or column)
    # The numeric passthrough block comes after the categorical one, in this order.
    return names + list(NUMERIC)


def _explainer(fitted):
    _, model = _parts(fitted)
    try:
        return shap.TreeExplainer(model)
    except Exception as exc:
        raise ExplainError(
            f"{type(model).__name__} cannot be explained exactly; approve a tree-based model"
        ) from exc


def _explainable_rows(frame):
    # Explaining a row the model never saw a label for says nothing, and transforming all
    # 132k rows exhausts memory. Only labelled rows are explained.
    if target_column() not in frame.columns:
        return frame
    return frame[frame[target_column()].notna()]


def _values(fitted, frame):
    # SHAP wants the transformed matrix, and the shape differs between libraries: some
    # return a list per class, others a 3-D array.
    prep, _ = _parts(fitted)
    transformed = prep.transform(_explainable_rows(frame))
    try:
        raw = _explainer(fitted).shap_values(transformed)
    except Exception as exc:
        # A RandomForest fails SHAP's additivity check in this shap/sklearn combination,
        # so the model cannot be explained exactly and is refused rather than approximated.
        raise ExplainError(
            f"{type(_parts(fitted)[1]).__name__} cannot be explained exactly: {exc}"
        ) from exc
    array = np.asarray(raw)
    # Both supported models return (rows, features, classes). Anything else is a shape we
    # have not verified, so it fails loudly instead of being interpreted wrongly.
    if array.ndim != 3:
        raise ExplainError(f"unexpected SHAP output shape {array.shape}")
    return [array[:, :, index] for index in range(array.shape[2])]


def global_importance(fitted, frame, class_index=0, max_rows=500):
    # Average absolute contribution per original feature for one class, strongest first.
    # Capped at max_rows: a deterministic head sample, so two runs agree.
    frame = _explainable_rows(frame).head(max_rows)
    blocks = _values(fitted, frame)
    if class_index >= len(blocks):
        raise ExplainError(f"class_index {class_index} out of range for {len(blocks)} classes")
    names = feature_names(fitted)
    block = np.abs(blocks[class_index]).mean(axis=0)

    totals = {}
    for name, value in zip(names, block):
        totals[name] = totals.get(name, 0.0) + float(value)

    ranked = sorted(totals.items(), key=lambda item: (-item[1], item[0]))
    return [{"feature": name, "mean_abs": round(value, 4)} for name, value in ranked]


def local_contributions(fitted, frame, row=0, class_index=0):
    # One row, one class: the signed push each feature gave, largest absolute first.
    blocks = _values(fitted, frame)
    if class_index >= len(blocks):
        raise ExplainError(f"class_index {class_index} out of range for {len(blocks)} classes")
    names = feature_names(fitted)
    values = blocks[class_index][row]

    totals = {}
    for name, value in zip(names, values):
        totals[name] = totals.get(name, 0.0) + float(value)

    ranked = sorted(totals.items(), key=lambda item: (-abs(item[1]), item[0]))
    return [{"feature": name, "contribution": round(value, 4)} for name, value in ranked]


def predicted_class(fitted, frame, row=0):
    # Predicting over the whole file exhausts memory, and an unlabelled row has no
    # explanation anyway, so this stays on the same subset as the explanations.
    rows = _explainable_rows(frame)
    code = fitted["pipeline"].predict(rows)[row]
    return fitted["classes"][code]
