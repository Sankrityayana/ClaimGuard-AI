import streamlit as st

from frontend.ui import client, contribution_rows, model_picker, show_error

st.header("Classify a denial")

st.caption(
    "Pick a stored denial record and ask the approved model which category it belongs to. "
    "The explanation shows what pushed the answer, in the model's own units."
)

model_id = model_picker("Model version")
record_id = st.number_input("Denial record id", min_value=1, step=1, value=1)

if st.button("Classify"):
    try:
        prediction = client().classify(int(record_id), model_id)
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
        st.bar_chart({"contribution": [row["contribution"] for row in rows]},
                     x=None, y="contribution", horizontal=True)
        st.table(rows)
        st.caption(
            f"Base value {explanation['base_value']:+.3f}; base plus the contributions equals "
            "the model's raw output for this class."
        )
