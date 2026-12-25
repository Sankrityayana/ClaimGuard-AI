import os
from functools import lru_cache

import requests

# A free host that has gone to sleep takes about 30-50s to answer the first request, so a
# read that gives up at 30 fails on a cold start.
DEFAULT_TIMEOUT = 60
# Uploading parses an 18 MB workbook (~15s) and may hit a cold start first; training fits
# four models over every labelled row. Neither fits in a page-load budget.
UPLOAD_TIMEOUT = 300
TRAIN_TIMEOUT = 300


class ApiError(Exception):
    # The API returns {"error": {code, message, field}}; the page shows the message as-is.
    def __init__(self, status, code, message, field=None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.field = field


class ApiClient:
    def __init__(self, base_url, token, timeout=DEFAULT_TIMEOUT):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def _request(self, method, path, timeout=None, **kwargs):
        headers = {}
        # The token goes only where it is required, so a GET cannot leak it into a log.
        if method in {"POST", "PATCH"}:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            response = requests.request(
                method,
                f"{self.base_url}{path}",
                headers=headers,
                timeout=self.timeout if timeout is None else timeout,
                **kwargs,
            )
        except requests.Timeout as exc:
            limit = self.timeout if timeout is None else timeout
            raise ApiError(0, "timeout", f"the API did not answer within {limit}s") from exc
        except requests.RequestException as exc:
            raise ApiError(0, "unreachable", "the API is not reachable") from exc

        if response.status_code >= 400:
            body = {}
            try:
                body = response.json().get("error", {})
            except ValueError:
                pass
            raise ApiError(
                response.status_code,
                body.get("code", "http_error"),
                body.get("message", f"request failed with {response.status_code}"),
                body.get("field"),
            )
        if response.headers.get("content-type", "").startswith("text/csv"):
            return response.text
        return response.json()

    def health(self):
        return self._request("GET", "/health")

    def upload_dataset(self, filename, content, sheet="Flat Data"):
        return self._request(
            "POST",
            "/api/v1/datasets/upload",
            files={"file": (filename, content)},
            params={"sheet": sheet},
            timeout=UPLOAD_TIMEOUT,
        )

    def list_datasets(self, limit=50):
        return self._request("GET", "/api/v1/datasets", params={"limit": limit})

    def records(self, dataset_id, limit=200):
        return self._request(
            "GET", f"/api/v1/datasets/{dataset_id}/records", params={"limit": limit}
        )

    def quality(self, dataset_id):
        return self._request("GET", f"/api/v1/datasets/{dataset_id}/quality")

    def overview(self, dataset_id):
        return self._request("GET", "/api/v1/analytics/overview", params={"dataset_id": dataset_id})

    def train_model(self, dataset_id, algorithm="xgboost", seed=7):
        return self._request(
            "POST",
            "/api/v1/models/train",
            json={"dataset_id": dataset_id, "algorithm": algorithm, "seed": seed},
            timeout=TRAIN_TIMEOUT,
        )

    def list_models(self):
        return self._request("GET", "/api/v1/models")

    def model_metrics(self, model_id):
        return self._request("GET", f"/api/v1/models/{model_id}/metrics")

    def approve_model(self, model_id):
        return self._request("POST", f"/api/v1/models/{model_id}/approve")

    def classify(self, record_id, model_version_id=None):
        return self._request(
            "POST",
            "/api/v1/classifications",
            json={"record_id": record_id, "model_version_id": model_version_id},
        )

    def explanation(self, prediction_id):
        return self._request("GET", f"/api/v1/classifications/{prediction_id}/explanation")

    def list_investigations(self, status=None, limit=50):
        params = {"limit": limit}
        if status is not None:
            params["status"] = status
        return self._request("GET", "/api/v1/investigations", params=params)

    def update_investigation(self, investigation_id, status, note=None, reviewer=None):
        return self._request(
            "PATCH",
            f"/api/v1/investigations/{investigation_id}",
            json={"status": status, "note": note, "reviewer": reviewer},
        )

    def denials(self, dataset_id, dimension):
        return self._request(
            "GET",
            "/api/v1/analytics/denials",
            params={"dataset_id": dataset_id, "dimension": dimension},
        )


def _setting(name, default=""):
    # Streamlit Community Cloud keeps dashboard secrets in st.secrets, not in the environment,
    # so the deployed app would otherwise call localhost. The environment still wins locally.
    value = os.environ.get(name)
    if value:
        return value
    try:
        import streamlit as st

        return st.secrets.get(name, default)
    except Exception:
        return default


@lru_cache
def get_client():
    return ApiClient(
        base_url=_setting("API_BASE_URL", "http://localhost:8000"),
        token=_setting("API_TOKEN", ""),
    )
