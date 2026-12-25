"""Guardrails and their eval-only off switch (docs/agents.md, Score records and attack set).

The attack table needs a "before" number, which needs each guardrail to be
switchable off. That is only ever allowed inside an eval run. Production code
reads `Guardrails.current()`, which refuses to return a relaxed configuration
unless the process was started as an eval AND is not production.
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from enum import StrEnum


class Guardrail(StrEnum):
    CATALOGUE_CHECK = "catalogue_check"
    PLAN_VALIDATOR = "plan_validator"
    SCHEMA_VALIDATION = "schema_validation"
    APPROVAL_GATE = "approval_gate"


class GuardrailOverrideError(Exception):
    """Raised when something tries to relax a guardrail outside an eval run."""


@dataclass(frozen=True)
class Guardrails:
    disabled: frozenset[Guardrail] = frozenset()

    def enabled(self, guardrail: Guardrail) -> bool:
        return guardrail not in self.disabled

    @classmethod
    def all_on(cls) -> "Guardrails":
        return cls()

    @classmethod
    def for_eval(
        cls, disabled: frozenset[Guardrail], env: dict[str, str] | None = None
    ) -> "Guardrails":
        """Relax guardrails for an eval run. Refuses in production or outside EVAL_MODE."""
        environ = os.environ if env is None else env
        if environ.get("EVAL_MODE") != "1":
            raise GuardrailOverrideError("guardrails can only be relaxed when EVAL_MODE=1")
        if environ.get("ENVIRONMENT", "").lower() in {"production", "prod", "staging"}:
            raise GuardrailOverrideError("guardrails cannot be relaxed in a deployed environment")
        return cls(disabled)


_ACTIVE: ContextVar[Guardrails | None] = ContextVar("guardrails", default=None)


def current() -> Guardrails:
    """What production code consults. All on unless an eval run relaxed something."""
    return _ACTIVE.get() or Guardrails()


@contextmanager
def use(guardrails: Guardrails, env: dict[str, str] | None = None) -> Iterator[None]:
    """Apply a configuration for the duration of the block. Relaxing needs an eval run."""
    if guardrails.disabled:
        Guardrails.for_eval(guardrails.disabled, env)  # raises outside EVAL_MODE or in production
    token = _ACTIVE.set(guardrails)
    try:
        yield
    finally:
        _ACTIVE.reset(token)
