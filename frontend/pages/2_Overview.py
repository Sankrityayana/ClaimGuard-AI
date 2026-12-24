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

from frontend.ui import client, dataset_picker, denial_rate, show_error  # noqa: E402
from frontend.view import format_summary  # noqa: E402

st.header("Denial overview")

dataset_id = dataset_picker()
if dataset_id is not None:
    try:
        summary = client().overview(dataset_id)
    except Exception as error:
        show_error(error)
    else:
        left, middle, right = st.columns(3)
        left.metric("Rows", f"{summary['rows']:,}")
        # delta_color="off": the number is a rate, not a change over time, and an arrow would
        # contradict the line below saying this file has no dates.
        middle.metric(
            "Denied (count)",
            f"{summary['denied']:,}",
            denial_rate(summary["rate"]),
            delta_color="off",
        )
        right.metric(
            "Denied (amount)",
            f"{summary['denied_with_amount']:,}",
            denial_rate(summary["rate_by_amount"]),
            delta_color="off",
        )

        st.caption(
            "Two definitions, both shown: a line counts as denied when its denial count is "
            "above zero, and again when its denial amount is above zero. They disagree by a "
            "small margin, so neither is presented as the only truth."
        )

        if summary.get("by_payer"):
            # by_payer is {payer: {rows, denied, rate}}, not {payer: count}: formatting it
            # here would be a second copy of a rule that already lives in view.format_summary.
            st.subheader("By payer")
            formatted = format_summary(summary)
            st.table(sorted(formatted["payers"], key=lambda row: -row["denied"]))
            st.caption(formatted["by_amount"])
