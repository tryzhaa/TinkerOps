"""The create-event form's rules, without a database."""

from datetime import UTC, datetime
from decimal import Decimal

from routes.event_form import parse_brief

NOW = datetime(2026, 12, 23, 9, 0, tzinfo=UTC)
TZ = "Asia/Kolkata"


def _fields(**over: str) -> dict[str, str]:
    base = {
        "title": "Git study jam",
        "event_type": "study_jam",
        "mode": "offline",
        "date": "2026-12-30",
        "start_time": "15:00",
        "end_time": "17:00",
        "venue": "Lab 2",
        "mentor": "Arjun",
        "departments": "CSE, ECE",
        "years": "2",
        "budget": "1500",
    }
    return {**base, **over}


def test_a_complete_offline_form_becomes_a_brief() -> None:
    brief, problems = parse_brief(_fields(), TZ, NOW)
    assert problems == []
    assert brief is not None
    assert brief.venue_text == "Lab 2" and brief.online_link is None
    assert brief.target_departments == ["CSE", "ECE"]
    assert brief.budget_amount == Decimal("1500")


def test_times_are_read_in_the_chapter_time_zone_and_stored_in_utc() -> None:
    brief, _ = parse_brief(_fields(), TZ, NOW)
    assert brief is not None
    # 15:00 in Kolkata (UTC+5:30) is 09:30 UTC.
    assert brief.starts_at == datetime(2026, 12, 30, 9, 30, tzinfo=UTC)
    assert brief.ends_at == datetime(2026, 12, 30, 11, 30, tzinfo=UTC)


def test_every_problem_is_reported_not_just_the_first() -> None:
    brief, problems = parse_brief({}, TZ, NOW)
    assert brief is None
    assert len(problems) >= 6


def test_an_offline_event_needs_a_venue_and_drops_a_stray_link() -> None:
    _, problems = parse_brief(_fields(venue=""), TZ, NOW)
    assert "An offline event needs a venue." in problems
    brief, _ = parse_brief(_fields(online_link="https://meet.test.invalid/x"), TZ, NOW)
    assert brief is not None and brief.online_link is None


def test_an_online_event_needs_an_https_link_and_drops_a_stray_venue() -> None:
    _, problems = parse_brief(_fields(mode="online", venue="", online_link="meet.test"), TZ, NOW)
    assert any("meeting link" in p for p in problems)
    brief, _ = parse_brief(
        _fields(mode="online", online_link="https://meet.test.invalid/x"), TZ, NOW
    )
    assert brief is not None and brief.venue_text is None


def test_a_link_with_another_scheme_is_refused() -> None:
    _, problems = parse_brief(
        _fields(mode="online", venue="", online_link="javascript:alert(1)"), TZ, NOW
    )
    assert any("meeting link" in p for p in problems)


def test_a_start_in_the_past_is_refused() -> None:
    _, problems = parse_brief(_fields(date="2026-12-01"), TZ, NOW)
    assert "The start is in the past." in problems


def test_the_end_must_follow_the_start() -> None:
    _, problems = parse_brief(_fields(end_time="14:00"), TZ, NOW)
    assert "The end must be after the start." in problems


def test_a_missing_end_is_fine() -> None:
    brief, _ = parse_brief(_fields(end_time=""), TZ, NOW)
    assert brief is not None and brief.ends_at is None


def test_a_bad_budget_is_refused_but_zero_is_allowed() -> None:
    for bad in ("", "abc", "-5", "NaN", "inf"):
        _, problems = parse_brief(_fields(budget=bad), TZ, NOW)
        assert any("budget" in p for p in problems), bad
    brief, _ = parse_brief(_fields(budget="0"), TZ, NOW)
    assert brief is not None and brief.budget_amount == 0


def test_departments_are_trimmed_and_deduplicated() -> None:
    brief, _ = parse_brief(_fields(departments=" CSE ,cse,, CSE\nECE"), TZ, NOW)
    assert brief is not None
    assert brief.target_departments == ["CSE", "cse", "ECE"]


def test_an_unknown_event_type_is_refused() -> None:
    _, problems = parse_brief(_fields(event_type="party"), TZ, NOW)
    assert "Choose an event type from the list." in problems
