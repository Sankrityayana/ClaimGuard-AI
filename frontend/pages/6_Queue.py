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

from frontend.ui import client, show_error  # noqa: E402

STATUSES = ["pending", "under_investigation", "resolved", "escalated", "closed"]

st.header("Investigation queue")
st.caption(
    "Ordered by priority score: denial amount, category severity and payer, weighted in "
    "config/priority.yaml. The score is computed when a file is uploaded, so changing the "
    "weights affects the next upload, not the rows already queued."
)

status_filter = st.selectbox("Filter by status", ["all"] + STATUSES)
try:
    queue = client().list_investigations(
        status=None if status_filter == "all" else status_filter
    )
except Exception as error:
    show_error(error)
    queue = []

if not queue:
    st.info("Nothing in the queue yet.")
else:
    st.table(
        [
            {
                "id": row["id"],
                "record": row["denial_record_id"],
                "status": row["status"],
                "priority": f"{row['priority_score']:.3f}",
                "reviewer": row["reviewer"] or "—",
            }
            for row in queue
        ]
    )

    st.divider()
    st.subheader("Update one")
    investigation_id = st.selectbox("Investigation", [row["id"] for row in queue])
    new_status = st.selectbox("New status", STATUSES)
    note = st.text_input("Note", value="")
    reviewer = st.text_input("Reviewer", value="")

    if st.button("Save"):
        try:
            updated = client().update_investigation(
                investigation_id, new_status, note=note or None, reviewer=reviewer or None
            )
        except Exception as error:
            show_error(error)
        else:
            st.success(f"Investigation #{updated['id']} is now {updated['status']}.")
