"""The helper's side of the API: outbound requests only, authenticated by one bearer token."""

from typing import Any

import httpx

from helper import VERSION


class HelperClient:
    def __init__(self, base_url: str, token: str, http: httpx.Client | None = None) -> None:
        self._http = http or httpx.Client(base_url=base_url, timeout=30)
        self._headers = {"Authorization": f"Bearer {token}", "X-Helper-Version": VERSION}

    def _post(self, path: str, **kwargs: Any) -> httpx.Response:
        response = self._http.post(path, headers=self._headers, **kwargs)
        response.raise_for_status()
        return response

    def heartbeat(self) -> None:
        self._post("/helper/heartbeat")

    def claim(self) -> dict[str, Any] | None:
        return self._post("/helper/claim").json()["job"]

    def submit(self, job_id: str, data: bytes) -> None:
        self._post(f"/helper/jobs/{job_id}/result", content=data)

    def fail(self, job_id: str, error: str) -> None:
        self._post(f"/helper/jobs/{job_id}/fail", json={"error": error})

    def progress(self, job_id: str) -> None:
        self._post(f"/helper/jobs/{job_id}/heartbeat")

    def done(self, job_id: str, result: dict[str, Any]) -> None:
        self._post(f"/helper/jobs/{job_id}/done", json=result)
