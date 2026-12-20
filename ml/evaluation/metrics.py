import warnings
from collections import Counter

from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    confusion_matrix,
    f1_score,
    recall_score,
)


def majority_baseline(y_true):
    # The floor every model must clear. Predicting the commonest category is what a lazy
    # system does, and without it a macro-F1 of 0.35 looks like progress.
    labels = sorted({str(value) for value in y_true})
    most_common = Counter(str(value) for value in y_true).most_common(1)[0][0]
    predicted = [most_common] * len(y_true)
    return evaluate(y_true, predicted, labels)


def evaluate(y_true, y_pred, labels):
    actual = [str(value) for value in y_true]
    predicted = [str(value) for value in y_pred]
    present = [label for label in labels if label in set(actual) | set(predicted)]

    # Scoring over the union means a class predicted but never present is still scored, so
    # sklearn warns about it. That warning is the behaviour we want, not a problem.
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="y_pred contains classes not in y_true")
        macro = f1_score(actual, predicted, labels=present, average="macro", zero_division=0)
        weighted = f1_score(actual, predicted, labels=present, average="weighted", zero_division=0)
        accuracy = accuracy_score(actual, predicted)
        balanced = balanced_accuracy_score(actual, predicted)
        recalls = recall_score(actual, predicted, labels=present, average=None, zero_division=0)
        matrix = confusion_matrix(actual, predicted, labels=present).tolist()

    return {
        "labels": present,
        "macro_f1": round(float(macro), 4),
        "weighted_f1": round(float(weighted), 4),
        "accuracy": round(float(accuracy), 4),
        "balanced_accuracy": round(float(balanced), 4),
        "per_class_recall": {
            label: round(float(value), 4)
            for label, value in zip(present, recalls)
        },
        "confusion": matrix,
        "support": {label: actual.count(label) for label in present},
    }
