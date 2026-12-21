import os
from functools import lru_cache

import requests

DEFAULT_TIMEOUT = 30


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

    def _request(self, method, path, **kwargs):
        headers = {}
        # The token goes only where it is required, so a GET cannot leak it into a log.
        if method in {"POST", "PATCH"}:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            response = requests.request(
                method, f"{self.base_url}{path}", headers=headers, timeout=self.timeout, **kwargs
            )
        except requests.Timeout as exc:
            raise ApiError(0, "timeout", f"the API did not answer within {self.timeout}s") from exc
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
        )

    def list_datasets(self, limit=50):
        return self._request("GET", "/api/v1/datasets", params={"limit": limit})

    def quality(self, dataset_id):
        return self._request("GET", f"/api/v1/datasets/{dataset_id}/quality")

    def overview(self, dataset_id):
        return self._request("GET", "/api/v1/analytics/overview", params={"dataset_id": dataset_id})

    def denials(self, dataset_id, dimension):
        return self._request(
            "GET",
            "/api/v1/analytics/denials",
            params={"dataset_id": dataset_id, "dimension": dimension},
        )


@lru_cache
def get_client():
    return ApiClient(
        base_url=os.environ.get("API_BASE_URL", "http://localhost:8000"),
        token=os.environ.get("API_TOKEN", ""),
    )
