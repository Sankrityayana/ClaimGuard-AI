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
            st.table(
                [
                    {
                        "value": row["value"],
                        "count": row["count"],
                        "rate": denial_rate(row["rate"]),
                    }
                    for row in rows
                ]
            )
            st.caption(f"rate column: {body['measure']}")
            st.caption(
                "A breakdown is a description, not a cause. The strongest association found in "
                "this file is weak, so a tall bar means 'look here first', not 'this is why'."
            )
