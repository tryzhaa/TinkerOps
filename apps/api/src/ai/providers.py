"""Which model backs the adapter, chosen by configuration (docs/agents.md).

The provider decision is still open: it is made by running the golden set against
two or three free-tier candidates. Gemini is the first candidate registered. When no
provider is configured, or its key is missing, `provider_from_env` returns None and
every AI feature degrades to its by-hand equivalent.
"""

import os
from collections.abc import Callable

from ai import gemini
from ai.adapter import Provider, ProviderError

_REGISTRY: dict[str, Callable[[], Provider]] = {}


def register(name: str, factory: Callable[[], Provider]) -> None:
    _REGISTRY[name] = factory


def provider_from_env() -> Provider | None:
    """The configured provider, or None when none is configured or the name is unknown."""
    name = os.environ.get("AI_PROVIDER", "").strip().lower()
    factory = _REGISTRY.get(name)
    if factory is None:
        return None
    try:
        return factory()
    except ProviderError:
        return None  # configured but unusable (for example, no key): degrade, don't crash


register("gemini", gemini.from_env)
