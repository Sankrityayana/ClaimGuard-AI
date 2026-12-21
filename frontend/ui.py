import streamlit as st

from frontend.api_client import ApiError, get_client


def client():
    return get_client()


def show_error(error):
    # A page must never print a traceback: the message from the API is the useful part.
    if isinstance(error, ApiError):
        st.error(error.message)
        if error.field:
            st.caption(f"field: {error.field}")
    else:
        st.error(f"unexpected error: {type(error).__name__}")


def dataset_picker(state_key="dataset_id"):
    try:
        listing = client().list_datasets()
    except ApiError as error:
        show_error(error)
        return None
    if not listing["items"]:
        st.warning("No dataset yet — upload one first.")
        return None
    labels = {
        f"#{item['id']} {item['filename']} ({item['rows']} rows)": item["id"]
        for item in listing["items"]
    }
    choice = st.selectbox("Dataset", list(labels), key=state_key)
    return labels[choice]


def attempt_upload(api, filename, content, sheet):
    # Returns (result, error) and never raises, so a page can render either outcome without
    # a try/except of its own.
    try:
        return api.upload_dataset(filename, content, sheet=sheet), None
    except ApiError as error:
        return None, error
    except Exception as error:  # noqa: BLE001 - a page must not show a traceback
        return None, error


def denial_rate(value):
    return "—" if value is None else f"{value * 100:.2f}%"
