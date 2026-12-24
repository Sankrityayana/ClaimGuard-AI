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

from frontend.ui import (  # noqa: E402
    client,
    contribution_rows,
    dataset_picker,
    model_picker,
    record_picker,
    show_error,
)

st.header("Classify a denial")

st.caption(
    "Pick a stored denial record and ask the approved model which category it belongs to. "
    "The explanation shows what pushed the answer, in the model's own units."
)

model_id = model_picker("Model version")
dataset_id = dataset_picker()
record_id = record_picker(dataset_id)

if st.button("Classify", disabled=record_id is None):
    try:
        prediction = client().classify(record_id, model_id)
        explanation = client().explanation(prediction["id"])
    except Exception as error:
        show_error(error)
    else:
        left, middle = st.columns(2)
        left.metric("Predicted category", prediction["predicted_category"])
        middle.metric("Score", f"{prediction['score']:.3f}")
        st.caption(
            "The score is the model's confidence in its own answer, not a calibrated "
            "probability. A score of 0.6 does not mean 60% of such claims are this category."
        )

        rows = contribution_rows(explanation["contributions"])
        st.subheader("What pushed this answer")
        # Indexed by feature name: an unlabelled axis of row numbers says nothing.
        chart = {row["feature"]: row["contribution"] for row in rows}
        st.bar_chart(chart, x_label="contribution", horizontal=True)
        st.table(rows)
        st.caption(
            f"Base value {explanation['base_value']:+.3f}; base plus the contributions equals "
            "the model's raw output for this class."
        )
