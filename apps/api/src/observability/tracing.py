"""One root trace per event run, one span per task (docs/agents.md, Tracing).

The state machine's single step executor is the only caller, so no agent or
adapter traces itself. Langfuse is optional: with no keys configured every call
is a no-op, so tests and local development need no network and no account.
Span metadata passes through the redaction scrubber before it is sent.
"""

import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Protocol
from uuid import uuid4

from observability.redaction import scrub


class TraceBackend(Protocol):
    """The slice of Langfuse the engine needs; a fake satisfies it in tests."""

    def create_trace(self, trace_id: str, name: str, metadata: Mapping[str, Any]) -> None: ...

    def create_span(
        self,
        trace_id: str,
        name: str,
        metadata: Mapping[str, Any],
        parent_id: str | None,
    ) -> str: ...

    def end_span(self, span_id: str, metadata: Mapping[str, Any]) -> None: ...

    def add_event(self, trace_id: str, name: str, metadata: Mapping[str, Any]) -> None: ...


class NullBackend:
    """Used when Langfuse is not configured."""

    def create_trace(self, _trace_id: str, _name: str, _metadata: Mapping[str, Any]) -> None:
        return None

    def create_span(
        self,
        _trace_id: str,
        _name: str,
        _metadata: Mapping[str, Any],
        _parent_id: str | None,
    ) -> str:
        return uuid4().hex

    def end_span(self, _span_id: str, _metadata: Mapping[str, Any]) -> None:
        return None

    def add_event(self, _trace_id: str, _name: str, _metadata: Mapping[str, Any]) -> None:
        return None


@dataclass
class Tracer:
    backend: TraceBackend = field(default_factory=NullBackend)

    def start_event_run(self, event_id: str) -> str:
        """Create the root trace and return its id, to be stored on `events.trace_id`.

        The id is derived from nothing personal. It is generated once and then
        never changed, so every later task span nests under the same root.
        """
        trace_id = uuid4().hex
        self.backend.create_trace(trace_id, "event_run", scrub({"event_id": event_id}))
        return trace_id

    @contextmanager
    def task_span(
        self, trace_id: str, task_type: str, kind: str, **metadata: Any
    ) -> Iterator[dict[str, Any]]:
        """Open a span for one task. The caller adds outcome fields to the yielded dict."""
        span_id = self.backend.create_span(
            trace_id, task_type, scrub({"kind": kind, **metadata}), None
        )
        result: dict[str, Any] = {}
        try:
            yield result
        except Exception as exc:
            result["error_type"] = type(exc).__name__
            raise
        finally:
            self.backend.end_span(span_id, scrub(result))

    def record(self, trace_id: str, name: str, **metadata: Any) -> None:
        """A span event for something between tasks, e.g. a brief_version increment."""
        self.backend.add_event(trace_id, name, scrub(metadata))


def tracer_from_env() -> Tracer:
    """A real Langfuse tracer when keys are present, otherwise a no-op one."""
    if not (os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY")):
        return Tracer()
    # Imported lazily so the dependency is only exercised when configured.
    from observability.langfuse_backend import LangfuseBackend

    return Tracer(LangfuseBackend())


_TRACER: Tracer | None = None


def get_tracer() -> Tracer:
    """The process-wide tracer, built from the environment on first use."""
    global _TRACER
    if _TRACER is None:
        _TRACER = tracer_from_env()
    return _TRACER


def set_tracer(tracer: Tracer | None) -> None:
    """Replace the tracer (tests); None rebuilds it from the environment next time."""
    global _TRACER
    _TRACER = tracer
