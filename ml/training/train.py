import hashlib

import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold
from sklearn.tree import DecisionTreeClassifier
from xgboost import XGBClassifier

from ml.data.dictionary import target_column, usable_columns
from ml.evaluation.metrics import evaluate, majority_baseline
from ml.preprocessing.features import build_pipeline

GROUP_COLUMN = "Patient Number"


def candidate_models(seed):
    # Four, as planned: a baseline, an interpretable one, an ensemble and a boosted one.
    return {
        "logistic": LogisticRegression(max_iter=1000, class_weight="balanced", random_state=seed),
        "tree": DecisionTreeClassifier(max_depth=6, class_weight="balanced", random_state=seed),
        "forest": RandomForestClassifier(
            n_estimators=200, class_weight="balanced", random_state=seed, n_jobs=1
        ),
        "xgboost": XGBClassifier(
            n_estimators=200,
            max_depth=4,
            learning_rate=0.1,
            random_state=seed,
            n_jobs=1,
            verbosity=0,
        ),
    }


def groups_of(frame):
    # Hashed in memory: the identifier is needed for splitting, never for storage or output.
    return frame[GROUP_COLUMN].map(
        lambda value: hashlib.sha256(str(value).encode()).hexdigest()[:12]
    )


def encode_labels(y):
    # XGBoost rejects string labels, so every model gets integer codes and the mapping is
    # carried alongside, which also keeps the classes in a stable order.
    codes, uniques = pd.factorize(y)
    return codes, [str(value) for value in uniques]


def labelled(frame):
    # The classifier needs a label; unlabelled rows are analytics, not training data.
    return frame[frame[target_column()].notna()].reset_index(drop=True)


def train_all(frame, seed=7, folds=5):
    data = labelled(frame)
    features = list(usable_columns())
    label = target_column()

    # The frame keeps Patient Number, but it is never passed to the model as a feature.
    x = data[features]
    labels_series = data[label].astype(str)
    groups = groups_of(data)

    results = {"baseline": majority_baseline(list(labels_series)), "models": {}}
    folds_split = list(GroupKFold(n_splits=folds).split(x, labels_series, groups=groups))

    for name, estimator in candidate_models(seed).items():
        fold_scores = []
        for train_index, test_index in folds_split:
            # Encoded per fold: a global mapping can leave gaps when a fold's training set
            # lacks a rare category, and XGBoost rejects non-contiguous classes.
            y_train = labels_series.iloc[train_index]
            codes, fold_classes = encode_labels(y_train)
            pipeline = build_pipeline(estimator)
            pipeline.fit(x.iloc[train_index], codes)
            predicted = [fold_classes[code] for code in pipeline.predict(x.iloc[test_index])]
            actual = list(labels_series.iloc[test_index])
            fold_scores.append(evaluate(actual, predicted, sorted(set(labels_series))))

        results["models"][name] = {
            "fold_macro_f1": [score["macro_f1"] for score in fold_scores],
            "mean_macro_f1": round(
                sum(score["macro_f1"] for score in fold_scores) / len(fold_scores), 4
            ),
            "last_fold": fold_scores[-1],
        }

    results["folds"] = len(folds_split)
    results["rows"] = int(len(data))
    results["features"] = features
    results["classes"] = sorted(set(labels_series))
    return results


def best_model(results):
    # Chosen on mean macro-F1 across folds, never on a single lucky fold.
    models = results["models"]
    if not models:
        return None
    return max(models.items(), key=lambda item: (item[1]["mean_macro_f1"], item[0]))[0]


def beat_baseline(results, model_name):
    # How far a named model clears the floor, in macro-F1 points.
    baseline = results["baseline"]["macro_f1"]
    return round(results["models"][model_name]["mean_macro_f1"] - baseline, 4)


def beats_baseline(results):
    baseline = results["baseline"]["macro_f1"]
    return any(stats["mean_macro_f1"] > baseline for stats in results["models"].values())


def fit_final(frame, model_name, seed=7):
    # The artifact the app serves: the whole pipeline, fitted on every labelled row.
    data = labelled(frame)
    codes, classes = encode_labels(data[target_column()].astype(str))
    pipeline = build_pipeline(candidate_models(seed)[model_name])
    pipeline.fit(data[list(usable_columns())], codes)
    return {"pipeline": pipeline, "classes": classes}


def predict_labels(fitted, frame):
    # The single place where integer codes become the category names a user sees.
    codes = fitted["pipeline"].predict(frame[list(usable_columns())])
    return [fitted["classes"][code] for code in codes]
