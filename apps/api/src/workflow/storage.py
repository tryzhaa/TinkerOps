"""Where rendered files live (PDFs and posters).

Production is Supabase Storage (docs/architecture.md). Until that is configured,
files go to a local directory, which is also what the tests and a laptop demo use.
The interface is two methods so the backend can change without touching callers.
"""

import os
import uuid
from pathlib import Path
from typing import Protocol

import httpx


class Storage(Protocol):
    def put(self, key: str, data: bytes) -> str: ...
    def get(self, path: str) -> bytes: ...


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self.root = root

    def put(self, key: str, data: bytes) -> str:
        # `key` is built by this code from ids and a fixed extension, but is checked anyway.
        target = (self.root / key).resolve()
        if self.root.resolve() not in target.parents:
            raise ValueError("storage key escapes the storage directory")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return key

    def get(self, path: str) -> bytes:
        target = (self.root / path).resolve()
        if self.root.resolve() not in target.parents:
            raise ValueError("storage path escapes the storage directory")
        return target.read_bytes()


class SupabaseStorage:
    """Supabase Storage over its REST API, using the service key held only by the API.

    UNVERIFIED against a live project: exercised through a fake transport in the tests.
    The bucket must be private; the lead sees files only through the API's own routes.
    """

    def __init__(self, url: str, service_key: str, bucket: str, client: httpx.Client | None = None):
        self._base = f"{url.rstrip('/')}/storage/v1/object/{bucket}"
        self._headers = {"Authorization": f"Bearer {service_key}", "apikey": service_key}
        self._client = client or httpx.Client(timeout=30)

    def put(self, key: str, data: bytes) -> str:
        response = self._client.post(
            f"{self._base}/{key}",
            content=data,
            headers={
                **self._headers,
                "x-upsert": "true",
                "Content-Type": "application/octet-stream",
            },
        )
        response.raise_for_status()
        return key

    def get(self, path: str) -> bytes:
        response = self._client.get(f"{self._base}/{path}", headers=self._headers)
        response.raise_for_status()
        return response.content


def storage_from_env() -> Storage:
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    bucket = os.environ.get("STORAGE_BUCKET")
    if url and key and bucket:
        return SupabaseStorage(url, key, bucket)
    return LocalStorage(Path(os.environ.get("STORAGE_DIR", "storage")))


def new_key(event_id: uuid.UUID, kind: str, extension: str) -> str:
    return f"{event_id}/{kind}-{uuid.uuid4().hex[:12]}.{extension}"
