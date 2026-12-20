from sklearn.compose import ColumnTransformer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

from ml.data.dictionary import usable_columns

# Split by type once, so the feature list cannot drift from the dictionary.
NUMERIC = ("Units",)
CATEGORICAL = tuple(name for name in usable_columns() if name not in NUMERIC)


def build_preprocessor():
    # handle_unknown="ignore" keeps inference from crashing on a new CPT code, but it hides
    # the event, so unseen_categories() reports it separately.
    return ColumnTransformer(
        [
            ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), list(CATEGORICAL)),
            ("num", "passthrough", list(NUMERIC)),
        ],
        remainder="drop",
    )


def build_pipeline(estimator):
    # Preprocessing and model travel together, so a saved artifact cannot be applied to
    # differently-encoded input.
    return Pipeline([("prep", build_preprocessor()), ("model", estimator)])


def unseen_categories(fitted_pipeline, frame):
    # Compares the incoming values against the categories the encoder actually learned.
    encoder = fitted_pipeline.named_steps["prep"].named_transformers_["cat"]
    found = []
    for name, known in zip(CATEGORICAL, encoder.categories_):
        values = set(frame[name].dropna().astype(str).unique())
        learned = {str(value) for value in known}
        for value in sorted(values - learned):
            found.append(f"{name}={value}")
    return found
