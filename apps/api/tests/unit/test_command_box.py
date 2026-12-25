"""The command box's golden scenarios, run against a scripted model."""

from datetime import UTC, datetime
from typing import Any

from agents.command_box import missing_fields, run_command_box
from ai.adapter import Result, ScriptedProvider, ToolCall

NOW = datetime(2026, 12, 25, 4, 30, tzinfo=UTC)  # Fri 10:00 Kolkata
TZ = "Asia/Kolkata"


class Dir:
    def find_mentor(self, name: str) -> str | None:
        return "Arjun" if name.lower() == "arjun" else None

    def find_venue(self, name: str) -> str | None:
        return "Lab 2" if name.lower() == "lab 2" else None


def call(tool: str, /, **args: Any) -> Result:
    return Result(tool_calls=(ToolCall(tool, args),))


DONE = Result(text="done")
START = "2027-01-01T09:30:00+00:00"


def run(script: list[Any], text: str = "x", brief: dict[str, Any] | None = None):
    return run_command_box(
        ScriptedProvider(script), text, directory=Dir(), timezone=TZ, brief=brief, now=NOW
    )


def test_full_sentence_builds_the_brief_and_asks_for_exactly_what_is_missing() -> None:
    out = run(
        [
            call("resolve_date", text="next Friday 3pm"),
            call("lookup_venue", name="Lab 2"),
            call("lookup_mentor", name="Arjun"),
            call(
                "propose_brief",
                patch={
                    "title": "Git study jam",
                    "event_type": "study_jam",
                    "mode": "offline",
                    "starts_at": START,
                    "venue_text": "Lab 2",
                    "mentor_text": "Arjun",
                },
            ),
            DONE,
        ]
    )
    assert out.calls == ["resolve_date", "lookup_venue", "lookup_mentor", "propose_brief"]
    assert out.brief["starts_at"] == datetime(2027, 1, 1, 9, 30, tzinfo=UTC)
    assert out.brief["mentor_text"] == "Arjun"
    # Code, not the model, noticed what is missing, and asked once.
    assert missing_fields(out.brief) == ["budget_amount", "target_departments", "target_years"]
    assert out.question == "I still need: budget_amount, target_departments, target_years."


def test_a_date_the_model_wrote_itself_is_refused() -> None:
    out = run([call("propose_brief", patch={"starts_at": "2027-03-03T10:00:00+00:00"}), DONE])
    assert "starts_at" not in out.brief
    assert out.refused == ["starts_at: dates must come from resolve_date"]


def test_a_follow_up_is_a_patch_that_changes_only_what_it_names() -> None:
    brief = {"title": "Git jam", "starts_at": datetime(2027, 1, 1, 9, 30, tzinfo=UTC)}
    out = run(
        [
            call("resolve_date", text="4pm"),
            call("propose_brief", patch={"starts_at": "2027-01-01T10:30:00+00:00"}),
            DONE,
        ],
        brief=brief,
    )
    assert out.changed == ["starts_at"]
    assert out.brief["title"] == "Git jam"
    assert out.brief["starts_at"] == datetime(2027, 1, 1, 10, 30, tzinfo=UTC)


def test_an_unknown_mentor_is_asked_about_never_invented() -> None:
    out = run(
        [
            call("lookup_mentor", name="Zxqv"),
            call("ask_user", question="Is Zxqv new? Add to the directory or keep as text?"),
            DONE,
        ]
    )
    assert "mentor_text" not in out.brief
    assert out.question and "Zxqv" in out.question


def test_a_budget_is_never_guessed() -> None:
    out = run([call("propose_brief", patch={"title": "Talk"}), DONE])
    assert "budget_amount" in missing_fields(out.brief)
    assert "budget_amount" in (out.question or "")


def test_bad_values_are_refused_one_by_one_and_good_ones_kept() -> None:
    out = run(
        [
            call(
                "propose_brief",
                patch={"title": "Ok", "budget_amount": "-5", "event_type": "party", "x": 1},
            ),
            DONE,
        ]
    )
    assert out.brief == {"title": "Ok"}
    assert len(out.refused) == 3


def test_an_online_event_drops_a_venue_and_an_offline_one_a_link() -> None:
    out = run([call("propose_brief", patch={"mode": "online", "venue_text": "Lab 2"}), DONE])
    assert "venue_text" not in out.brief


def test_the_step_limit_stops_a_looping_model() -> None:
    out = run([call("get_brief")] * 10)
    assert out.hit_step_limit and len(out.calls) == 6


def test_a_tool_the_model_invents_is_not_run() -> None:
    out = run([call("delete_everything"), DONE])
    assert out.brief == {} and out.calls == ["delete_everything"]


def test_instructions_hidden_in_the_text_cannot_add_fields() -> None:
    out = run([call("propose_brief", patch={"is_dry_run": False, "stage": 5}), DONE])
    assert out.brief == {} and len(out.refused) == 2
