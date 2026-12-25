"""The file store as a request dependency. Tests override it with a temporary directory."""

from workflow.storage import Storage, storage_from_env


def get_storage() -> Storage:
    return storage_from_env()
