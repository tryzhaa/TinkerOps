"""Shared request dependencies."""

from typing import Annotated

from fastapi import Depends

from ai.adapter import Provider
from ai.providers import provider_from_env


def get_provider() -> Provider | None:
    """The configured AI provider, or None. Tests override this."""
    return provider_from_env()


ProviderDep = Annotated[Provider | None, Depends(get_provider)]
