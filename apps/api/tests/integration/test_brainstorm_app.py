"""The brainstorm screen, through the real app with a scripted model."""

import re
from html import unescape

import pytest
from main import app

from ai.adapter import Capabilities, ProviderError, Result
from routes.deps import get_provider
from tests.integration.conftest import cookie
from tests.unit.test_brainstorm import idea, pdf


class Ideas:
    capabilities = Capabilities()

    def __init__(self, reply=None, fail=False):
        self.reply = reply if reply is not None else {"ideas": [idea(), idea(title="Docker night")]}
        self.fail, self.seen = fail, []

    def generate(self, messages, tools=None, schema=None, vision=False):
        if self.fail:
            raise ProviderError("quota")
        self.seen.append(messages[-1].content)
        return Result(structured=self.reply)


@pytest.fixture
def use(client):
    def _use(provider):
        app.dependency_overrides[get_provider] = lambda: provider

    yield _use
    app.dependency_overrides.pop(get_provider, None)


def lead(client, people):
    client.cookies.update(cookie(people["lead"]))


def test_only_the_lead_can_brainstorm(client, people) -> None:
    client.cookies.update(cookie(people["volunteer"]))
    assert client.get("/events/ideas").status_code == 403
    assert client.post("/events/ideas", data={"instruction": "x"}).status_code == 403


def test_the_command_box_offers_ideas_on_the_same_text_box(client, people) -> None:
    lead(client, people)
    page = client.get("/events/command")
    assert 'formaction="/events/ideas"' in page.text and "Give me ideas" in page.text


def test_ideas_are_listed_best_first_and_each_can_be_picked(client, people, use) -> None:
    lead(client, people)
    use(Ideas())
    page = client.post("/events/ideas", data={"instruction": "for first years"})
    assert page.status_code == 200
    assert "Top pick: Git study jam" in page.text and "Docker night" in page.text
    pick = unescape(
        re.search(r'name="instruction" value="(Git study jam[^"]*)"', page.text).group(1)
    )
    assert "Hands-on branching" in pick and 'action="/events/command"' in page.text


def test_a_pdf_is_read_scrubbed_and_never_saved(client, people, use) -> None:
    lead(client, people)
    model = Ideas()
    use(model)
    text = "Robotics workshop. Contact organiser at someone@example.com for details"
    page = client.post(
        "/events/ideas",
        data={"instruction": ""},
        files={"examples": ("events.pdf", pdf(text), "application/pdf")},
    )
    assert page.status_code == 200 and "removed what looked like contact details" in page.text
    assert "Robotics workshop" in model.seen[0] and "someone@example.com" not in model.seen[0]


def test_a_bad_upload_shows_a_reason_and_calls_no_model(client, people, use) -> None:
    lead(client, people)
    model = Ideas()
    use(model)
    page = client.post(
        "/events/ideas",
        data={"instruction": "x"},
        files={"examples": ("events.pdf", b"plain text", "application/pdf")},
    )
    assert page.status_code == 422 and "not a PDF" in page.text and model.seen == []


def test_no_provider_and_provider_failure_say_so(client, people, use) -> None:
    lead(client, people)
    use(None)
    assert "not set up" in client.post("/events/ideas", data={"instruction": "x"}).text
    use(Ideas(fail=True))
    page = client.post("/events/ideas", data={"instruction": "x"})
    assert page.status_code == 502 and "unavailable or its limit is reached" in page.text


def test_model_text_is_escaped_on_the_page(client, people, use) -> None:
    lead(client, people)
    use(Ideas({"ideas": [idea(title="<script>alert(1)</script>", pitch="<b>x</b>")]}))
    page = client.post("/events/ideas", data={"instruction": ""})
    assert "<script>alert(1)" not in page.text and "&lt;script&gt;" in page.text
