import sys
from pathlib import Path

import streamlit as st

# Streamlit Cloud puts the main script's folder on sys.path, not the repository root, so the
# frontend package is not importable there without this.
ROOT = Path(__file__).resolve().parents[2]
# Guarded: Streamlit re-runs the page on every interaction and an unguarded insert would
# append a duplicate entry each time.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from frontend.ui import client, dataset_picker, model_picker, show_error  # noqa: E402

st.header("Model")

st.caption(
    "Trains on the denied lines only. The split groups by patient, so no patient appears in "
    "both training and test — a random split would inflate every score."
)

dataset_id = dataset_picker()
algorithm = st.selectbox("Algorithm", ["xgboost", "forest", "logistic", "tree"])
if st.button("Train", disabled=dataset_id is None):
    with st.spinner("Training — about 30 seconds"):
        try:
            version = client().train_model(dataset_id, algorithm=algorithm)
        except Exception as error:
            show_error(error)
        else:
            st.success(f"Trained model #{version['id']} as version {version['version']}.")

st.divider()
st.subheader("Versions")

model_id = model_picker()
if model_id is not None:
    try:
        metrics = client().model_metrics(model_id)
    except Exception as error:
        show_error(error)
    else:
        left, middle = st.columns(2)
        left.metric("Macro-F1", f"{metrics['macro_f1']:.3f}")
        baseline = metrics.get("baseline_macro_f1")
        middle.metric("Majority baseline", "—" if baseline is None else f"{baseline:.3f}")

        if baseline is not None:
            gain = metrics["macro_f1"] - baseline
            st.caption(
                f"The model clears the floor by {gain:+.3f} macro-F1. The baseline is what "
                "always predicting the commonest category scores, and it is shown here so the "
                "first number cannot be read as skill on its own."
            )

        if metrics.get("per_class"):
            st.subheader("Per-class recall")
            st.table(
                [
                    {"category": name, "recall": f"{value:.2f}"}
                    for name, value in sorted(metrics["per_class"].items(), key=lambda i: -i[1])
                ]
            )
            st.caption(
                "Categories with few rows score badly, and their recall is unreliable rather "
                "than wrong. The count behind each one is in the model card."
            )

    if st.button("Approve this model for classification"):
        try:
            approved = client().approve_model(model_id)
        except Exception as error:
            show_error(error)
        else:
            st.success(f"Model #{approved['id']} is now {approved['stage']}.")
