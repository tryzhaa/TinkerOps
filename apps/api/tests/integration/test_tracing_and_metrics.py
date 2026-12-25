"""One root trace per event, a span per task, and the usage page the lead reads."""

from collections.abc import Mapping
from typing import Any

import pytest
import sqlalchemy as sa

from observability.tracing import Tracer, set_tracer
from tests.integration.conftest import cookie
from tests.integration.test_letter_flow import (
    HEADERS,
    _approve_next,
    _create,
    _drain_helper,
    _pending,
    helper_env,  # noqa: F401  (a fixture used by name)
)


class Recorder:
    def __init__(self) -> None:
        self.traces: list[tuple[str, str, Mapping[str, Any]]] = []
        self.spans: list[tuple[str, str, Mapping[str, Any]]] = []
        self.ends: list[Mapping[str, Any]] = []
        self.events: list[tuple[str, str, Mapping[str, Any]]] = []

    def create_trace(self, trace_id, name, metadata):
        self.traces.append((trace_id, name, metadata))

    def create_span(self, trace_id, name, metadata, parent_id):
        self.spans.append((trace_id, name, metadata))
        return f"span{len(self.spans)}"

    def end_span(self, span_id, metadata):
        self.ends.append(metadata)

    def add_event(self, trace_id, name, metadata):
        self.events.append((trace_id, name, metadata))


@pytest.fixture
def recorder():
    backend = Recorder()
    set_tracer(Tracer(backend))
    yield backend
    set_tracer(None)


def test_one_root_trace_per_event_and_every_span_nests_under_it(
    client, people, engine, helper_env, recorder  # noqa: F811
) -> None:
    event = _create(client, people, dry_run="1")
    with engine.connect() as c:
        stored = c.execute(
            sa.text("SELECT trace_id FROM events WHERE id = :e"), {"e": event}
        ).scalar_one()
    assert [t[0] for t in recorder.traces] == [stored] and recorder.traces[0][1] == "event_run"
    _approve_next(client, event, engine)
    client.post(f"/approvals/{_pending(engine, event)['letter_text']}/approve")
    _drain_helper(client, helper_env)
    names = {s[1] for s in recorder.spans}
    assert {"approval", "draft_letter", "poster_brief", "caption_instagram"} <= names
    assert {s[0] for s in recorder.spans} == {stored}  # no orphan trace
    assert any(e[1] == "helper_job" and e[2]["state"] == "claimed" for e in recorder.events)
    assert {e[0] for e in recorder.events} == {stored}


def test_approval_spans_carry_the_role_and_never_an_email_or_id(
    client, people, engine, recorder
) -> None:
    event = _create(client, people)
    _approve_next(client, event, engine)
    approvals = [s for s in recorder.spans if s[1] == "approval"]
    assert (
        approvals and approvals[0][2]["role"] == "lead" and approvals[0][2]["outcome"] == "approved"
    )
    everything = str(recorder.spans) + str(recorder.ends) + str(recorder.events)
    for _, email in people.values():
        assert email not in everything
    for user_id, _ in people.values():
        assert user_id not in everything


def test_the_generation_span_names_the_prompt_and_whether_ai_was_used(
    client, people, engine, recorder
) -> None:
    event = _create(client, people, dry_run="1", description="Bring laptops.")
    _approve_next(client, event, engine)
    drafted = next(m for m in recorder.ends if m.get("prompt_version", "").startswith("letter@"))
    assert drafted["ai"] is True and drafted["latency_ms"] >= 0


def test_a_brief_edit_records_a_span_event(client, people, engine, recorder) -> None:
    event = _create(client, people)
    _approve_next(client, event, engine)
    page = client.get(f"/events/{event}/edit").text
    version = page.split('name="expected_version" value="')[1].split('"')[0]
    from tests.integration.conftest import FORM

    reply = client.post(
        f"/events/{event}/edit",
        data={**FORM, "title": "Git study jam v2", "expected_version": version, "confirm": "1"},
    )
    assert reply.status_code in (200, 303)
    assert any(e[1] == "brief_version" and e[2]["version"] == 2 for e in recorder.events)


def test_the_usage_page_shows_rates_fallbacks_and_requests(
    client, people, engine, helper_env  # noqa: F811
) -> None:
    event = _create(client, people, dry_run="1")
    _approve_next(client, event, engine)
    pending = _pending(engine, event)
    client.post(f"/approvals/{pending['letter_text']}/approve")
    caption = _pending(engine, event)["caption_instagram"]
    client.post(f"/approvals/{caption}/reject", data={"reason": "no"})
    page = client.get("/metrics")
    assert page.status_code == 200
    assert "Letter text" in page.text and "100%" in page.text and "0%" in page.text
    assert "Draft letter" in page.text and "AI requests per day" in page.text


def test_the_usage_page_is_for_the_lead_only(client, people) -> None:
    client.cookies.update(cookie(people["volunteer"]))
    assert client.get("/metrics").status_code == 403
    client.cookies.clear()
    assert client.get("/metrics").status_code == 401


def test_metrics_with_no_data_say_so(client, people) -> None:
    client.cookies.update(cookie(people["lead"]))
    text = client.get("/metrics").text
    assert "Spend is zero" in text and HEADERS["X-Helper-Version"] == "1.0.0"
