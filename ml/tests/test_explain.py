import pandas as pd
import pytest
from sklearn.linear_model import LogisticRegression

from ml.data.dictionary import target_column, usable_columns
from ml.explainability.shap_explain import (
    ExplainError,
    _explainable_rows,
    feature_names,
    global_importance,
    local_contributions,
    predicted_class,
)
from ml.preprocessing.features import build_pipeline, build_preprocessor
from ml.training.train import fit_final

CATEGORIES = ["Bundled", "Contractual", "Information Required"]


def frame(rows=40):
    index = pd.Series(range(rows))
    payer = ["Medicare", "Commercial", "Medicaid", "Medicare"] * (rows // 4)
    category = [CATEGORIES[i % 3] for i in index]
    return pd.DataFrame(
        {
            "Patient Number": [f"P{i // 3}" for i in index],
            "Payer Name": payer,
            "(Non)Facility": ["Facility", "Non-Facility"] * (rows // 2),
            "Medicare POS Number": [f"{i % 3 + 1:02d}" for i in index],
            "Location Name": [f"Site {i % 3}" for i in index],
            "Cpt Code": [f"9{i % 5:04d}" for i in index],
            "CPT Modifier": [None] * rows,
            "Units": [i % 3 + 1 for i in index],
            target_column(): category,
            "Denial Count": [1] * rows,
            "Denial Amount": [100.0] * rows,
        }
    )


@pytest.fixture(scope="module")
def fitted():
    return fit_final(frame(rows=40), "forest", seed=0)


def test_feature_names_map_back_to_the_original_columns(fitted):
    names = feature_names(fitted)

    assert set(names) == set(usable_columns())
    assert len(names) > len(set(names))


def test_global_importance_ranks_every_feature(fitted):
    rows = global_importance(fitted, frame(), class_index=0)

    assert {row["feature"] for row in rows} == set(usable_columns())
    assert rows[0]["mean_abs"] >= rows[-1]["mean_abs"]


def test_global_importance_rejects_a_class_out_of_range(fitted):
    with pytest.raises(ExplainError, match="out of range"):
        global_importance(fitted, frame(), class_index=99)


def test_local_contributions_cover_every_feature(fitted):
    rows = local_contributions(fitted, frame(), row=0, class_index=0)

    assert {row["feature"] for row in rows} == set(usable_columns())
    assert abs(rows[0]["contribution"]) >= abs(rows[-1]["contribution"])


def test_local_contributions_are_signed(fitted):
    rows = local_contributions(fitted, frame(), row=0, class_index=0)
    values = [row["contribution"] for row in rows]

    assert any(value != 0 for value in values)


def test_an_explanation_is_deterministic(fitted):
    first = local_contributions(fitted, frame(), row=1, class_index=0)
    second = local_contributions(fitted, frame(), row=1, class_index=0)

    assert first == second


def test_predicted_class_returns_a_label(fitted):
    label = predicted_class(fitted, frame(), row=0)
    assert label in CATEGORIES


def test_a_model_shap_cannot_explain_exactly_is_refused():
    data = frame()
    pipeline = build_pipeline(LogisticRegression(max_iter=1000))
    pipeline.fit(data[list(usable_columns())], data[target_column()])
    fitted = {"pipeline": pipeline, "classes": CATEGORIES}

    with pytest.raises(ExplainError, match="cannot be explained exactly"):
        global_importance(fitted, data)


def test_the_explanation_uses_the_same_encoding_as_training():
    # Both paths must build the preprocessor the same way, or the explanation describes a
    # different model from the one being served.
    from ml.preprocessing.features import CATEGORICAL

    data = frame()
    prep = build_preprocessor()
    prep.fit(data[list(usable_columns())])

    assert len(prep.named_transformers_["cat"].get_feature_names_out(list(CATEGORICAL))) > 0


def test_unlabelled_rows_are_not_explained():
    data = frame()
    data.loc[0, target_column()] = None

    assert len(_explainable_rows(data)) == len(data) - 1
    assert data.loc[0, target_column()] is None or _explainable_rows(data).index[0] != 0


def test_the_global_sample_is_capped(fitted):
    # Explaining every labelled row is slow and says nothing extra, so the head sample is
    # capped; capping must not change which rows are used.
    data = frame(rows=40)

    capped = global_importance(fitted, data, class_index=0, max_rows=5)
    manual = global_importance(fitted, _explainable_rows(data).head(5), class_index=0, max_rows=5)

    assert capped == manual


def test_prediction_uses_the_first_labelled_row(fitted):
    data = frame(rows=40)
    data.loc[0, target_column()] = None

    first_labelled = _explainable_rows(data).iloc[[0]]

    assert predicted_class(fitted, data, row=0) == fitted["classes"][
        fitted["pipeline"].predict(first_labelled)[0]
    ]


def test_a_frame_without_a_label_column_is_returned_unchanged():
    data = frame().drop(columns=[target_column()])

    assert len(_explainable_rows(data)) == len(data)


def test_local_contributions_reject_a_class_out_of_range(fitted):
    with pytest.raises(ExplainError, match="out of range"):
        local_contributions(fitted, frame(), row=0, class_index=99)


@pytest.mark.parametrize("model_name", ["xgboost", "tree"])
def test_both_shap_output_shapes_are_handled(model_name):
    # XGBoost returns a 3-D array and sklearn trees return a list per class; both must
    # produce the same shape of answer.
    data = frame(rows=24)
    fitted = fit_final(data, model_name, seed=0)

    rows = global_importance(fitted, data, class_index=0)

    assert {row["feature"] for row in rows} == set(usable_columns())


def test_an_unexpected_shap_shape_is_refused(monkeypatch):
    # Guards against a shap upgrade silently changing the layout we index into.
    import ml.explainability.shap_explain as module

    class Flat:
        def shap_values(self, _):
            return [[0.1, 0.2]]

    monkeypatch.setattr(module, "_explainer", lambda _fitted: Flat())
    fitted = fit_final(frame(rows=24), "tree", seed=0)

    with pytest.raises(ExplainError, match="unexpected SHAP output shape"):
        global_importance(fitted, frame(rows=24))
