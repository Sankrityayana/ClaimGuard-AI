import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.app.services.datasets import UploadError, analyse_upload  # noqa: E402
from frontend.view import format_summary  # noqa: E402

st.set_page_config(page_title="ClaimGuard AI", layout="wide")
st.title("ClaimGuard AI")
st.caption("Phase 3 slice — upload a workbook, see the denial rate with its denominator.")

uploaded = st.file_uploader("Workbook", type=["xlsx", "csv"])

if uploaded is not None:
    content = uploaded.getvalue()
    try:
        result = analyse_upload(uploaded.name, content)
    except UploadError as exc:
        st.error(f"Rejected: {exc}")
    else:
        report = result["report"]
        st.subheader("Validation")
        st.write(
            f"{report['rows']:,} rows, {report['columns']} columns, "
            f"{report['duplicates']:,} whole-row duplicates"
        )
        if report["high_null"]:
            nulls = ", ".join(f"{n} ({p}%)" for n, p in report["high_null"])
            st.warning(f"Columns above 20% null: {nulls}")

        view = format_summary(result["summary"])
        st.subheader("Denials")
        st.metric("Denial rate", view["headline"])
        st.caption(view["by_amount"])
        st.table(view["payers"])
