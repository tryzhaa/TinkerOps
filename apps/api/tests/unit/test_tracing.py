from collections.abc import Mapping
from typing import Any

import pytest

from observability.tracing import Tracer


class FakeBackend:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def create_trace(self, trace_id: str, name: str, metadata: Mapping[str, Any]) -> None:
        self.calls.append(("trace", trace_id, dict(metadata)))

    def create_span(
        self, trace_id: str, name: str, metadata: Mapping[str, Any], parent_id: str | None
    ) -> str:
        self.calls.append(("span", trace_id, {"name": name, **metadata}))
        return "span-1"

    def end_span(self, span_id: str, metadata: Mapping[str, Any]) -> None:
        self.calls.append(("end", span_id, dict(metadata)))

    def add_event(self, trace_id: str, name: str, metadata: Mapping[str, Any]) -> None:
        self.calls.append(("event", trace_id, {"name": name, **metadata}))


def test_one_root_trace_is_created_per_event_run() -> None:
    backend = FakeBackend()
    trace_id = Tracer(backend).start_event_run("event-1")
    assert [c[0] for c in backend.calls] == ["trace"]
    assert backend.calls[0][1] == trace_id


def test_task_spans_nest_under_the_event_trace() -> None:
    backend = FakeBackend()
    tracer = Tracer(backend)
    trace_id = tracer.start_event_run("event-1")
    with tracer.task_span(trace_id, "draft_letter", "agent") as result:
        result["outcome"] = "approved"
    kinds = [c[0] for c in backend.calls]
    assert kinds == ["trace", "span", "end"]
    assert backend.calls[1][1] == trace_id
    assert backend.calls[2][2] == {"outcome": "approved"}


def test_a_failing_task_still_closes_its_span_and_records_the_error_type() -> None:
    backend = FakeBackend()
    tracer = Tracer(backend)
    with pytest.raises(RuntimeError), tracer.task_span("t", "portal_fill", "integration"):
        raise RuntimeError("boom")
    assert backend.calls[-1][0] == "end"
    assert backend.calls[-1][2]["error_type"] == "RuntimeError"


def test_span_metadata_is_redacted_before_it_is_sent() -> None:
    backend = FakeBackend()
    tracer = Tracer(backend)
    with tracer.task_span("t", "approve_letter", "approval", approver="lead@example.com"):
        pass
    assert "lead@example.com" not in str(backend.calls)


def test_between_task_events_are_recorded() -> None:
    backend = FakeBackend()
    Tracer(backend).record("t", "brief_version_incremented", version=2)
    assert backend.calls == [("event", "t", {"name": "brief_version_incremented", "version": 2})]


def test_without_keys_tracing_is_a_silent_no_op() -> None:
    tracer = Tracer()
    trace_id = tracer.start_event_run("event-1")
    with tracer.task_span(trace_id, "draft_letter", "agent"):
        pass
