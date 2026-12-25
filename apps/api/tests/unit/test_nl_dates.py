from datetime import UTC, datetime

from agents.nl_dates import resolve_date

TZ = "Asia/Kolkata"
# Friday 25 Dec 2026, 10:00 in Kolkata.
NOW = datetime(2026, 12, 25, 4, 30, tzinfo=UTC)


def test_next_friday_is_a_week_ahead_not_today() -> None:
    got = resolve_date("next Friday 3pm", TZ, now=NOW)
    assert got.starts_at == datetime(2027, 1, 1, 9, 30, tzinfo=UTC)


def test_tomorrow_with_a_morning_time() -> None:
    got = resolve_date("tomorrow 11am", TZ, now=NOW)
    assert got.starts_at == datetime(2026, 12, 26, 5, 30, tzinfo=UTC)


def test_a_bare_weekday_is_its_next_occurrence() -> None:
    got = resolve_date("Saturday 10am", TZ, now=NOW)
    assert got.starts_at == datetime(2026, 12, 26, 4, 30, tzinfo=UTC)


def test_twenty_four_hour_and_noon_and_minutes() -> None:
    assert resolve_date("2027-01-05 15:30", TZ, now=NOW).starts_at == datetime(
        2027, 1, 5, 10, 0, tzinfo=UTC
    )
    assert resolve_date("tomorrow noon", TZ, now=NOW).starts_at is not None
    assert resolve_date("tomorrow 3:15 pm", TZ, now=NOW).starts_at is not None


def test_a_missing_time_or_day_is_a_question_not_a_guess() -> None:
    assert "time" in (resolve_date("next Friday", TZ, now=NOW).problem or "")
    assert "day" in (resolve_date("3pm", TZ, now=NOW).problem or "")


def test_a_follow_up_keeps_the_part_it_does_not_mention() -> None:
    base = datetime(2027, 1, 1, 9, 30, tzinfo=UTC)  # Fri 15:00 IST
    assert resolve_date("4pm", TZ, base=base, now=NOW).starts_at == datetime(
        2027, 1, 1, 10, 30, tzinfo=UTC
    )
    assert resolve_date("Monday", TZ, base=base, now=NOW).starts_at == datetime(
        2026, 12, 28, 9, 30, tzinfo=UTC
    )


def test_the_past_and_nonsense_are_refused() -> None:
    assert resolve_date("today 9am", TZ, now=NOW).starts_at is None
    assert resolve_date("2026-02-30 3pm", TZ, now=NOW).starts_at is None
    assert resolve_date("13pm tomorrow", TZ, now=NOW).starts_at is None
