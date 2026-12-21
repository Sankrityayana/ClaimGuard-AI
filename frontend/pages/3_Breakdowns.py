import streamlit as st

from frontend.ui import client, dataset_picker, show_error

DIMENSIONS = {
    "Payer": "payer",
    "Location": "location",
    "Place of service": "pos",
    "Category": "category",
}

st.header("Breakdowns")

dataset_id = dataset_picker()
if dataset_id is not None:
    label = st.radio("Dimension", list(DIMENSIONS), horizontal=True)
    try:
        body = client().denials(dataset_id, DIMENSIONS[label])
    except Exception as error:
        show_error(error)
    else:
        rows = body["items"]
        if not rows:
            st.info("No denials to break down for this dimension.")
        else:
            st.table(rows)
            st.caption(
                "A breakdown is a description, not a cause. The strongest association found in "
                "this file is weak, so a tall bar means 'look here first', not 'this is why'."
            )
