"""Which model backs the adapter, chosen by configuration (docs/agents.md).

The provider decision is still open: it is made by running the golden set against
two or three free-tier candidates. Until one is registered here, `provider_from_env`
returns None and every AI feature degrades to its by-hand equivalent.
"""

import os
from collections.abc import Callable

from ai.adapter import Provider

_REGISTRY: dict[str, Callable[[], Provider]] = {}


def register(name: str, factory: Callable[[], Provider]) -> None:
    _REGISTRY[name] = factory


def provider_from_env() -> Provider | None:
    """The configured provider, or None when none is configured or the name is unknown."""
    name = os.environ.get("AI_PROVIDER", "").strip().lower()
    factory = _REGISTRY.get(name)
    return factory() if factory else None
