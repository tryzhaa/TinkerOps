"""The command box screen, through the real app with a scripted model."""

import json
import re
from html import unescape

import pytest
import sqlalchemy as sa
from main import app

from ai.adapter import Capabilities, ProviderError, Result, ToolCall
from routes.command_box import get_provider
from tests.integration.conftest import cookie

COMPLETE = {
    "title": "Git study jam", "event_type": "study_jam", "mode": "offline", "venue_text": "Lab 2",
    "mentor_text": "Arjun", "budget_amount": "1500", "target_departments": ["CSE"],
    "target_years": ["2"],
}  # fmt: skip


class Reactive:
    """Behaves like a model that resolves the date first, then proposes the brief."""

    capabilities = Capabilities()

    def __init__(self, patch, when="tomorrow 3pm", fail=False):
        self.patch, self.when, self.fail, self.seen = patch, when, fail, []

    def generate(self, messages, tools=None, schema=None, vision=False):
        if self.fail:
            raise ProviderError("quota")
        self.seen.append([m.content for m in messages])
        tool_msgs = [m for m in messages if m.role == "tool"]
        if not tool_msgs:
            return Result(tool_calls=(ToolCall("resolve_date", {"text": self.when}),))
        if len(tool_msgs) == 1:
            starts = json.loads(tool_msgs[0].content).get("starts_at")
            patch = {**self.patch, **({"starts_at": starts} if starts else {})}
            return Result(tool_calls=(ToolCall("propose_brief", {"patch": patch}),))
        return Result(text="done")


@pytest.fixture
def use(client):
    def _use(provider):
        app.dependency_overrides[get_provider] = lambda: provider

    yield _use
    app.dependency_overrides.pop(get_provider, None)


def draft_in(page) -> str:
    return unescape(re.search(r'name="draft" value="([^"]*)"', page.text).group(1))


def lead(client, people):
    client.cookies.update(cookie(people["lead"]))


def test_only_the_lead_can_use_the_command_box(client, people) -> None:
    client.cookies.update(cookie(people["volunteer"]))
    assert client.get("/events/command").status_code == 403
    assert client.post("/events/command", data={"instruction": "x"}).status_code == 403


def test_the_screen_offers_an_example_and_the_plain_form(client, people) -> None:
    lead(client, people)
    page = client.get("/events/command")
    assert "Study jam on Git, next Friday 3pm" in page.text and 'href="/events/new"' in page.text


def test_with_no_ai_configured_the_lead_gets_the_plain_form(client, people, use) -> None:
    lead(client, people)
    use(None)
    page = client.post("/events/command", data={"instruction": "Study jam tomorrow"})
    assert page.status_code == 200 and "The AI helper is not set up." in page.text
    assert '<form method="post" action="/events">' in page.text


def test_a_provider_failure_falls_back_with_the_draft_filled_in(client, people, use) -> None:
    lead(client, people)
    use(Reactive({}, fail=True))
    draft = json.dumps({"title": "Git study jam", "mentor_text": "Arjun"})
    page = client.post("/events/command", data={"instruction": "next", "draft": draft})
    assert "unavailable or its limit is reached" in page.text
    assert 'value="Git study jam"' in page.text and 'value="Arjun"' in page.text


def test_a_complete_sentence_is_confirmed_then_created_as_a_command_box_event(
    client, people, use, engine
) -> None:
    lead(client, people)
    use(Reactive(COMPLETE))
    page = client.post("/events/command", data={"instruction": "Study jam on Git tomorrow 3pm"})
    assert "Git study jam" in page.text and "15:00" in page.text and "Create event" in page.text
    made = client.post("/events/command/create", data={"draft": draft_in(page)})
    assert made.status_code == 303
    with engine.connect() as c:
        event = c.execute(
            sa.text("SELECT id, status::text s FROM events WHERE title='Git study jam'")
        ).one()
        source = c.execute(
            sa.text("SELECT source FROM event_brief_history WHERE event_id=:e"), {"e": event.id}
        ).scalar_one()
        items = c.execute(
            sa.text("SELECT count(*) FROM checklist_items WHERE event_id=:e"), {"e": event.id}
        ).scalar_one()
    assert (event.s, source, items) == ("draft", "command_box", 10)


def test_what_is_missing_is_asked_once_and_creation_is_not_offered(client, people, use) -> None:
    lead(client, people)
    use(Reactive({"title": "Git study jam", "event_type": "study_jam", "mode": "online"}))
    page = client.post("/events/command", data={"instruction": "A study jam tomorrow 3pm"})
    assert "I still need:" in page.text and "budget_amount" in page.text
    assert "Create event" not in page.text


def test_a_follow_up_changes_only_what_it_names(client, people, use) -> None:
    lead(client, people)
    use(Reactive(COMPLETE))
    first = client.post("/events/command", data={"instruction": "tomorrow 3pm"})
    use(Reactive({}, when="5pm"))
    second = client.post(
        "/events/command", data={"instruction": "make it 5pm", "draft": draft_in(first)}
    )
    before, after = json.loads(draft_in(first)), json.loads(draft_in(second))
    assert after["starts_at"] != before["starts_at"] and "17:00" in second.text
    assert {k: v for k, v in after.items() if k != "starts_at"} == {
        k: v for k, v in before.items() if k != "starts_at"
    }


def test_a_date_the_model_invents_is_refused_and_shown(client, people, use) -> None:
    lead(client, people)

    class Hostile(Reactive):
        def generate(self, messages, tools=None, schema=None, vision=False):
            if any(m.role == "tool" for m in messages):
                return Result(text="done")
            patch = {"title": "X", "starts_at": "2099-01-01T00:00:00+00:00"}
            return Result(tool_calls=(ToolCall("propose_brief", {"patch": patch}),))

    use(Hostile({}))
    page = client.post("/events/command", data={"instruction": "anything"})
    assert "dates must come from resolve_date" in page.text and "2099" not in page.text


def test_contact_details_are_removed_before_the_model_sees_the_text(client, people, use) -> None:
    lead(client, people)
    model = Reactive({})
    use(model)
    page = client.post(
        "/events/command",
        data={"instruction": "Jam tomorrow 3pm, ask asha@test.invalid or 98765 43210"},
    )
    sent = " ".join(model.seen[0])
    assert "asha@test.invalid" not in sent and "98765" not in sent
    assert "removed what looked like contact details" in page.text


def test_an_empty_instruction_is_refused(client, people, use) -> None:
    lead(client, people)
    use(Reactive({}))
    assert client.post("/events/command", data={"instruction": "  "}).status_code == 422


def test_a_tampered_draft_cannot_create_an_incomplete_or_past_event(
    client, people, use, engine
) -> None:
    lead(client, people)
    incomplete = client.post(
        "/events/command/create", data={"draft": json.dumps({"title": "Git study jam"})}
    )
    assert incomplete.status_code == 422 and "Name the mentor." in incomplete.text
    past = json.dumps({**COMPLETE, "budget_amount": "1", "starts_at": "2001-01-01T00:00:00+00:00"})
    assert (
        "The start is in the past."
        in client.post("/events/command/create", data={"draft": past}).text
    )
    with engine.connect() as c:
        assert (
            c.execute(
                sa.text("SELECT count(*) FROM events WHERE title='Git study jam'")
            ).scalar_one()
            == 0
        )


def test_a_post_from_another_site_is_refused(client, people, use) -> None:
    lead(client, people)
    use(Reactive({}))
    response = client.post(
        "/events/command",
        data={"instruction": "x"},
        headers={"Origin": "https://evil.test.invalid", "Host": "tinkops.test.invalid"},
    )
    assert response.status_code == 403
