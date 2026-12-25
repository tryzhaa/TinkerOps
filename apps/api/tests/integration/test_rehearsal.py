"""One full dry-run pass per event type (docs/testing-strategy.md, Layer 4).

Each rehearsal drives a dry-run event from the brief to everything approved and
asserts the three promises of a dry run: no real model is ever called, no outbound
action reaches a real adapter, and every approval gate appears on the way.
"""

import pytest
import sqlalchemy as sa
from main import app

from ai.adapter import Capabilities, ProviderError
from routes.deps import get_provider
from tests.integration.conftest import FORM, cookie
from tests.integration.test_letter_flow import helper_env  # noqa: F401  (a fixture used by name)
from tests.integration.test_letter_flow import (
    _approve_next,
    _drain_helper,
    _pending,
    _tasks,
)


class ExplodingProvider:
    """A real provider stand-in that fails the test if a dry run ever reaches it."""

    capabilities = Capabilities(tools=True, json_schema=True)
    calls = 0

    def generate(self, *_args, **_kwargs):
        type(self).calls += 1
        raise ProviderError("a dry-run event called the real model")


@pytest.fixture
def no_real_model():
    ExplodingProvider.calls = 0
    app.dependency_overrides[get_provider] = lambda: ExplodingProvider()
    yield
    app.dependency_overrides.pop(get_provider, None)
    assert ExplodingProvider.calls == 0, "a dry-run event reached the real model"


ONLINE = {
    "mode": "online",
    "venue": "",
    "online_link": "https://meet.example.com/abc",
}


def _rehearse(client, people, engine, helper_env, event_type, extra):  # noqa: F811
    client.cookies.update(cookie(people["lead"]))
    form = {**FORM, **extra, "event_type": event_type, "dry_run": "1", "description": "Bring ID."}
    event = client.post("/events", data=form).headers["location"].rsplit("/", 1)[1]
    _approve_next(client, event, engine)  # the plan
    offline = extra.get("mode", "offline") == "offline"
    seen = set()
    for _ in range(6):  # approve whatever is waiting, release what that unlocks
        pending = _pending(engine, event)
        pending.pop("portal_values", None)  # approved at the portal, not part of the dry run
        if not pending:
            break
        seen |= set(pending)
        for approval in pending.values():
            client.post(f"/approvals/{approval}/approve")
        _drain_helper(client, helper_env)
    return event, seen, offline


@pytest.mark.parametrize("event_type", ["study_jam", "workshop", "talk"])
@pytest.mark.parametrize("extra", [{}, ONLINE], ids=["offline", "online"])
def test_a_dry_run_rehearsal_reaches_the_end_with_every_gate_shown(
    client, people, engine, helper_env, no_real_model, event_type, extra  # noqa: F811
) -> None:
    event, seen, offline = _rehearse(client, people, engine, helper_env, event_type, extra)
    assert {"poster_brief", "caption_instagram", "message_whatsapp", "post_linkedin"} <= seen
    assert {"poster_feed", "poster_story", "poster_whatsapp"} <= seen
    assert ("letter_text" in seen) is offline and ("letter_pdf" in seen) is offline
    tasks = _tasks(engine, event)
    assert tasks["approve_promotion"] == "done" and tasks["checklist_seed"] == "done"
    assert all(status == "done" for task, status in tasks.items() if not task.startswith("portal"))
    with engine.connect() as c:
        calls = c.execute(
            sa.text("SELECT count(*) FILTER (WHERE used_ai) FROM ai_calls WHERE event_id = :e"),
            {"e": event},
        ).scalar_one()
        outbound = c.execute(
            sa.text("SELECT count(*) FROM outbound_log WHERE dry_run = false AND event_id = :e"),
            {"e": event},
        ).scalar_one()
    assert calls >= 4 and outbound == 0  # fixture AI only; nothing real went out
