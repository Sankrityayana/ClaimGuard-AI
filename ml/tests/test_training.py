import pandas as pd
import pytest

from ml.data.dictionary import target_column, usable_columns
from ml.evaluation.metrics import evaluate, majority_baseline
from ml.preprocessing.features import CATEGORICAL, NUMERIC, build_pipeline, unseen_categories
from ml.training.train import (
    beat_baseline,
    beats_baseline,
    best_model,
    candidate_models,
    fit_final,
    predict_labels,
    groups_of,
    labelled,
    train_all,
)

CATEGORIES = ["Bundled", "Contractual", "Information Required"]


def frame(rows=60, seed=0):
    # Deliberately learnable: the category follows the payer, so a model can beat chance.
    rng = pd.Series(range(rows))
    payer = ["Medicare", "Commercial"] * (rows // 2)
    category = [CATEGORIES[0] if p == "Medicare" else CATEGORIES[1] for p in payer]
    return pd.DataFrame(
        {
            "Patient Number": [f"P{i // 3}" for i in rng],
            "Payer Name": payer,
            "(Non)Facility": ["Facility"] * rows,
            "Medicare POS Number": ["01"] * rows,
            "Location Name": ["Site 1"] * rows,
            "Cpt Code": [f"9{i % 5:04d}" for i in rng],
            "CPT Modifier": [None] * rows,
            "Units": [i % 3 + 1 for i in rng],
            target_column(): category,
            "Denial Count": [1] * rows,
            "Denial Amount": [100.0] * rows,
        }
    )


def test_the_feature_split_matches_the_dictionary():
    assert set(CATEGORICAL) | set(NUMERIC) == set(usable_columns())
    assert NUMERIC == ("Units",)


def test_the_pipeline_fits_and_predicts():
    data = frame()
    pipeline = build_pipeline(candidate_models(0)["logistic"])
    pipeline.fit(data[list(usable_columns())], data[target_column()])

    predicted = pipeline.predict(data[list(usable_columns())])

    assert len(predicted) == len(data)


def test_unseen_categories_are_reported_not_hidden():
    train = frame(rows=40)
    test = frame(rows=40)
    test["Cpt Code"] = "99999"
    pipeline = build_pipeline(candidate_models(0)["logistic"])
    pipeline.fit(train[list(usable_columns())], train[target_column()])

    unseen = unseen_categories(pipeline, test)

    assert "Cpt Code=99999" in unseen


def test_no_unseen_categories_when_the_data_is_known():
    data = frame()
    pipeline = build_pipeline(candidate_models(0)["logistic"])
    pipeline.fit(data[list(usable_columns())], data[target_column()])

    assert unseen_categories(pipeline, data) == []


def test_majority_baseline_predicts_the_commonest_class():
    baseline = majority_baseline(["a", "a", "a", "b"])

    assert baseline["accuracy"] == 0.75
    assert baseline["support"]["a"] == 3


def test_macro_f1_on_a_known_case():
    # Two classes, three correct of four, one class entirely missed.
    score = evaluate(["a", "a", "b", "b"], ["a", "a", "a", "a"], ["a", "b"])

    assert score["accuracy"] == 0.5
    assert score["per_class_recall"]["a"] == 1.0
    assert score["per_class_recall"]["b"] == 0.0
    # class a scores F1 0.667, class b 0.0, so the macro average is 0.333.
    assert score["macro_f1"] == pytest.approx(0.3333, abs=1e-3)


def test_confusion_matrix_is_square_over_the_labels():
    score = evaluate(["a", "b", "b"], ["a", "a", "b"], ["a", "b"])

    assert len(score["confusion"]) == 2
    assert len(score["confusion"][0]) == 2


def test_labelled_rows_only():
    data = frame()
    data.loc[0, target_column()] = None

    assert len(labelled(data)) == len(data) - 1


def test_groups_are_hashed_not_raw():
    groups = groups_of(frame())
    assert not groups.str.startswith("P").any()
    assert groups.str.len().max() == 12


def test_patients_never_appear_in_two_folds():
    data = frame(rows=60)
    from sklearn.model_selection import GroupKFold

    x = data[list(usable_columns())]
    y = data[target_column()]
    groups = groups_of(data)

    for train_index, test_index in GroupKFold(n_splits=3).split(x, y, groups=groups):
        train_groups = set(groups.iloc[train_index])
        test_groups = set(groups.iloc[test_index])
        assert not (train_groups & test_groups)


def test_training_reports_the_baseline_and_every_model():
    results = train_all(frame(rows=60), seed=0, folds=3)

    assert "baseline" in results
    assert set(results["models"]) == {"logistic", "tree", "forest", "xgboost"}
    assert results["features"] == list(usable_columns())


def test_training_is_reproducible_with_a_fixed_seed():
    first = train_all(frame(rows=60), seed=3, folds=3)
    second = train_all(frame(rows=60), seed=3, folds=3)

    first_score = first["models"]["logistic"]["mean_macro_f1"]
    second_score = second["models"]["logistic"]["mean_macro_f1"]

    assert first_score == second_score
    assert first["models"]["forest"]["fold_macro_f1"] == second["models"]["forest"]["fold_macro_f1"]


def test_a_learnable_problem_beats_the_baseline():
    results = train_all(frame(rows=60), seed=0, folds=3)
    gap = beat_baseline(results, "logistic")

    assert beats_baseline(results)
    # The gap must be a real number: mean score minus baseline, not a placeholder.
    assert gap > 0
    assert gap == pytest.approx(
        results["models"]["logistic"]["mean_macro_f1"] - results["baseline"]["macro_f1"],
        abs=1e-4,
    )


def test_best_model_is_chosen_on_mean_fold_score():
    # Hand-built so the strongest model is not the first one in the dict.
    results = {
        "baseline": {"macro_f1": 0.1},
        "models": {
            "weak": {"mean_macro_f1": 0.2},
            "strong": {"mean_macro_f1": 0.8},
            "middling": {"mean_macro_f1": 0.5},
        },
    }

    assert best_model(results) == "strong"


def test_predicting_on_an_unseen_category_does_not_crash():
    # The encoder ignores unknown values so inference survives; the caller is told about
    # them separately. Crashing here would take the whole page down.
    train = frame(rows=40)
    pipeline = build_pipeline(candidate_models(0)["logistic"])
    pipeline.fit(train[list(usable_columns())], train[target_column()])

    unseen_row = train.iloc[[0]].copy()
    unseen_row["Cpt Code"] = "99999"
    predicted = pipeline.predict(unseen_row[list(usable_columns())])

    assert len(predicted) == 1


def test_fit_final_returns_a_usable_pipeline():
    fitted = fit_final(frame(), "logistic")
    data = frame()

    predicted = predict_labels(fitted, data)

    assert len(predicted) == len(data)
    assert set(predicted) <= set(CATEGORIES)


def test_best_model_is_none_when_nothing_was_trained():
    assert best_model({"baseline": {"macro_f1": 0.1}, "models": {}}) is None


def test_labels_outside_the_frame_are_not_scored():
    # A class the model never predicted and the fold never contained must not enter the
    # macro average, or the score depends on labels nobody supplied.
    score = evaluate(["a", "b"], ["a", "b"], ["a", "b", "c"])

    assert score["labels"] == ["a", "b"]
    assert score["macro_f1"] == 1.0
