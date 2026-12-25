"""A draft comes from the browser, so it is parsed as untrusted data."""

import json
from datetime import UTC, datetime
from decimal import Decimal

from agents import draft
from ai.providers import provider_from_env, register


def test_a_draft_survives_a_round_trip() -> None:
    brief = {
        "title": "Git jam",
        "starts_at": datetime(2027, 1, 1, 9, 30, tzinfo=UTC),
        "budget_amount": Decimal("1500"),
        "target_years": ["2"],
    }
    assert draft.load(draft.dump(brief)) == brief


def test_garbage_becomes_an_empty_draft_not_an_error() -> None:
    for raw in ("", "not json", "[1, 2]", "x" * (draft.MAX_DRAFT_BYTES + 1), "null"):
        assert draft.load(raw) == {}


def test_bad_values_are_dropped_one_by_one() -> None:
    raw = json.dumps(
        {
            "title": "ok",
            "starts_at": "yesterday",
            "budget_amount": "lots",
            "x": 5,
            "target_years": "2",
        }
    )
    assert draft.load(raw) == {"title": "ok"}


def test_form_values_use_the_chapter_time_zone() -> None:
    values = draft.form_values(
        {"starts_at": datetime(2027, 1, 1, 9, 30, tzinfo=UTC), "mentor_text": "Arjun"},
        "Asia/Kolkata",
    )
    assert (values["date"], values["start_time"], values["mentor"]) == (
        "2027-01-01",
        "15:00",
        "Arjun",
    )


def test_no_provider_is_configured_by_default(monkeypatch) -> None:
    monkeypatch.delenv("AI_PROVIDER", raising=False)
    assert provider_from_env() is None
    monkeypatch.setenv("AI_PROVIDER", "nonesuch")
    assert provider_from_env() is None


def test_a_registered_provider_is_chosen_by_name(monkeypatch) -> None:
    sentinel = object()
    register("unit-test", lambda: sentinel)  # type: ignore[arg-type, return-value]
    monkeypatch.setenv("AI_PROVIDER", " Unit-Test ")
    assert provider_from_env() is sentinel
