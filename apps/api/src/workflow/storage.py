"""Where rendered files live (PDFs and posters).

Production is Supabase Storage (docs/architecture.md). Until that is configured,
files go to a local directory, which is also what the tests and a laptop demo use.
The interface is two methods so the backend can change without touching callers.
"""

import os
import uuid
from pathlib import Path
from typing import Protocol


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


def storage_from_env() -> Storage:
    return LocalStorage(Path(os.environ.get("STORAGE_DIR", "storage")))


def new_key(event_id: uuid.UUID, kind: str, extension: str) -> str:
    return f"{event_id}/{kind}-{uuid.uuid4().hex[:12]}.{extension}"
