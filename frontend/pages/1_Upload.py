import streamlit as st

from frontend.ui import attempt_upload, client, show_error

st.header("Upload a workbook")
st.caption(
    "The file is validated and summarised, then the denied lines are stored. "
    "Patient identifiers are used for grouping at ingest and never saved."
)

uploaded = st.file_uploader("Denials workbook", type=["xlsx"])
sheet = st.text_input("Sheet name", value="Flat Data")

if st.button("Validate and store", disabled=uploaded is None):
    with st.spinner("Reading the workbook"):
        result, error = attempt_upload(client(), uploaded.name, uploaded.getvalue(), sheet)
    if error is not None:
        show_error(error)
    else:
        st.success(f"Stored as dataset #{result['id']} — {result['rows']} rows.")
        st.code(result["sha256"], language=None)
        st.session_state["dataset_id"] = result["id"]

st.divider()
st.subheader("What this data cannot do")
st.markdown(
    "- It cannot say whether a claim **will be denied** — there is no claim id and no dates\n"
    "- It cannot predict the **denial amount** — the amount is recorded after adjudication\n"
    "- It cannot show a **trend** — the file has no date column"
)
