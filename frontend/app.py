import streamlit as st

st.set_page_config(page_title="ClaimGuard AI", page_icon=None, layout="wide")
st.title("ClaimGuard AI")
st.caption("Denial analytics and category classification for revenue-cycle teams.")

st.markdown(
    """
Use the pages on the left:

1. **Upload** — load a Denials workbook and see what the data will and will not support
2. **Overview** — the denial rate, by both definitions, with the caveat attached
3. **Breakdowns** — payer, location, place of service, category
"""
)

st.info(
    "This build does not predict whether a claim will be denied. The workbook is a ledger "
    "with no claim identifiers and no dates, so there is nothing to predict from."
)
