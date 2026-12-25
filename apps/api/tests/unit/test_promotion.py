"""Poster choices, poster HTML, copy checks and the two specialists."""

from datetime import UTC, datetime

import pytest

from agents.copy import check_copy, run_copy_specialist
from agents.poster import run_poster_specialist
from ai.adapter import ProviderError, Result, ScriptedProvider, ToolCall
from ai.fixtures import FixtureProvider
from common.constants import ArtifactKind
from workflow.constraints import LIMITS
from workflow.copy_templates import template_copy
from workflow.poster import LAYOUTS, PALETTE, SIZES, check_choice, default_choice, poster_html

BRIEF = {
    "title": "Git study jam",
    "event_type": "study_jam",
    "starts_at": datetime(2099, 1, 15, 9, 30, tzinfo=UTC),
    "venue_text": "Lab 2",
    "online_link": None,
    "mentor_text": "Arjun",
    "target_departments": ["CSE", "ECE"],
    "target_years": ["2"],
}
FACTS = {"title": "Git study jam", "when": "Thu 15 Jan, 3:00 PM", "where": "Lab 2"}


def test_a_valid_choice_has_no_problems_and_each_default_is_valid() -> None:
    for event_type in ("study_jam", "workshop", "talk"):
        choice = default_choice(event_type, "T" * 90)
        assert check_choice(**choice.as_content()) == []


@pytest.mark.parametrize(
    ("layout", "colour", "headline", "fragment"),
    [
        ("neon", "midnight", "Hi", "layout"),
        ("split", "pink", "Hi", "colour"),
        ("split", "amber", " ", "empty"),
        ("split", "amber", "x" * 61, "limit"),
        ("split", "amber", "<b>Hi</b>", "plain text"),
    ],
)
def test_check_choice_rejects(layout: str, colour: str, headline: str, fragment: str) -> None:
    assert any(fragment in p for p in check_choice(layout, colour, headline))


@pytest.mark.parametrize("layout", list(LAYOUTS))
@pytest.mark.parametrize("size", list(SIZES))
def test_every_layout_renders_at_every_size_with_escaped_text(layout: str, size: str) -> None:
    choice = {"layout": layout, "colour": "amber", "headline": "<script>x</script>"}
    html = poster_html(BRIEF, choice, size, "Asia/Kolkata")
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert f"width:{SIZES[size][0]}px" in html and "Lab 2" in html and "3:00 PM" in html


def test_unknown_choices_fall_back_to_safe_defaults() -> None:
    html = poster_html(BRIEF, {"layout": "x", "colour": "y"}, "feed", "Asia/Kolkata")
    assert PALETTE["midnight"][0] in html and "Git study jam" in html


def test_the_poster_specialist_accepts_a_valid_pick() -> None:
    call = ToolCall(
        "propose_poster_brief", {"layout": "split", "colour": "sky", "headline": "Learn Git"}
    )
    result = run_poster_specialist(
        ScriptedProvider([Result(tool_calls=(call,)), Result(text="ok")]), FACTS
    )
    assert result.choice == {"layout": "split", "colour": "sky", "headline": "Learn Git"}


def test_the_poster_specialist_cannot_invent_a_layout() -> None:
    call = ToolCall("propose_poster_brief", {"layout": "neon", "colour": "sky", "headline": "x"})
    result = run_poster_specialist(
        ScriptedProvider([Result(tool_calls=(call,)), Result(text="ok")]), FACTS
    )
    assert result.choice is None and result.problems


def test_the_poster_specialist_survives_a_provider_failure() -> None:
    assert run_poster_specialist(ScriptedProvider([ProviderError("x")]), FACTS).choice is None


def test_the_fixture_provider_drives_both_specialists() -> None:
    assert run_poster_specialist(FixtureProvider(), FACTS).choice["layout"] == "bold-band"
    for kind in (ArtifactKind.CAPTION_INSTAGRAM, ArtifactKind.MESSAGE_WHATSAPP):
        assert run_copy_specialist(FixtureProvider(), kind, FACTS, {}).text


def test_check_copy_enforces_the_limit_and_invented_numbers() -> None:
    kind = ArtifactKind.CAPTION_INSTAGRAM
    assert any("limit 150" in p or "limit is 150" in p for p in check_copy(kind, "x" * 180, ""))
    assert check_copy(kind, "Join us on 15 Jan", "Thu 15 Jan") == []
    assert any("999" in p for p in check_copy(kind, "999 seats", "Thu 15 Jan"))


def test_a_long_caption_is_corrected_inside_the_loop() -> None:
    kind = ArtifactKind.CAPTION_INSTAGRAM
    long_draft, short = "Git " * 50, "Git study jam at Lab 2. Join us!"
    provider = ScriptedProvider(
        [
            Result(
                tool_calls=(
                    ToolCall("check_constraints", {"channel": "instagram", "text": long_draft}),
                )
            ),
            Result(
                tool_calls=(ToolCall("check_constraints", {"channel": "instagram", "text": short}),)
            ),
            Result(tool_calls=(ToolCall("propose_artifact", {"text": short}),)),
            Result(text="done"),
        ]
    )
    result = run_copy_specialist(provider, kind, FACTS, {})
    assert result.text == short
    assert result.calls == ["check_constraints", "check_constraints", "propose_artifact"]
    first_check = provider.calls[1][-1].content
    assert '"ok": false' in first_check and "limit is 150" in first_check


def test_an_over_long_proposal_is_refused_not_handed_over() -> None:
    provider = ScriptedProvider(
        [
            Result(tool_calls=(ToolCall("propose_artifact", {"text": "x" * 200}),)),
            Result(text="done"),
        ]
    )
    result = run_copy_specialist(provider, ArtifactKind.CAPTION_INSTAGRAM, FACTS, {})
    assert result.text is None and result.problems


def test_prior_approved_copy_is_available_to_the_agent() -> None:
    provider = ScriptedProvider(
        [
            Result(tool_calls=(ToolCall("get_prior_approved_copy", {"channel": "instagram"}),)),
            Result(text="done"),
        ]
    )
    run_copy_specialist(
        provider, ArtifactKind.CAPTION_INSTAGRAM, FACTS, {"instagram": ["Last time: Hello!"]}
    )
    assert "Last time: Hello!" in provider.calls[1][-1].content


def test_a_copy_provider_failure_leaves_no_text() -> None:
    result = run_copy_specialist(
        ScriptedProvider([ProviderError("x")]), ArtifactKind.POST_LINKEDIN, FACTS, {}
    )
    assert result.text is None


@pytest.mark.parametrize(
    "kind",
    [ArtifactKind.CAPTION_INSTAGRAM, ArtifactKind.MESSAGE_WHATSAPP, ArtifactKind.POST_LINKEDIN],
)
def test_template_copy_is_complete_and_within_limits(kind: ArtifactKind) -> None:
    text = template_copy(kind, BRIEF, "TinkerHub Demo", "Asia/Kolkata")
    assert "Git study jam" in text and len(text) <= LIMITS.get(kind, 10_000)


def test_the_instagram_template_shrinks_for_a_very_long_title() -> None:
    brief = {**BRIEF, "title": "A" * 400}
    text = template_copy(ArtifactKind.CAPTION_INSTAGRAM, brief, "C", "Asia/Kolkata")
    assert len(text) <= 150
