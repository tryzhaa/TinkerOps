"""Date resolution. Dates are resolved by code, never by the model.

This is an architectural invariant (CLAUDE.md): "next Friday 3pm" becomes a
timestamp in the chapter timezone before it ever reaches a prompt. Every stored
timestamp is UTC; the chapter timezone is what makes a wall-clock time
convertible to an instant at all.
"""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo


def chapter_now(timezone: str) -> datetime:
    """Current time in the chapter's timezone."""
    return datetime.now(ZoneInfo(timezone))


def to_utc(moment: datetime, timezone: str) -> datetime:
    """Interpret a naive wall-clock time as chapter-local and convert to UTC.

    Raises:
        ValueError: if `moment` already carries a timezone, which would make the
            chapter timezone silently irrelevant.
    """
    if moment.tzinfo is not None:
        raise ValueError("expected a naive wall-clock time; got an aware datetime")
    return moment.replace(tzinfo=ZoneInfo(timezone)).astimezone(ZoneInfo("UTC"))


def combine_local(day: date, wall_clock: time, timezone: str) -> datetime:
    """Combine a local date and time into a UTC instant."""
    return to_utc(datetime.combine(day, wall_clock), timezone)


def next_weekday(weekday: int, timezone: str, *, reference: date | None = None) -> date:
    """The next occurrence of `weekday` strictly after `reference`.

    "Next Friday" never means today, even when today is Friday: an event cannot
    be promoted for a day that is already underway.

    Args:
        weekday: Monday is 0, Sunday is 6, matching `date.weekday()`.
        timezone: chapter timezone, used to decide what "today" means.
        reference: defaults to today in the chapter timezone.
    """
    if not 0 <= weekday <= 6:
        raise ValueError(f"weekday must be 0-6, got {weekday}")
    today = reference or chapter_now(timezone).date()
    ahead = (weekday - today.weekday()) % 7
    return today + timedelta(days=ahead or 7)


def days_before(moment: datetime, days: int, timezone: str) -> datetime:
    """`days` local days before `moment`, preserving the local wall-clock time.

    Used for checklist and task due dates. Subtracting a timedelta from a UTC
    instant is not the same thing across a DST boundary, so the arithmetic is
    done in local time and converted back.
    """
    if days < 0:
        raise ValueError(f"days must be non-negative, got {days}")
    local = moment.astimezone(ZoneInfo(timezone))
    shifted = (local - timedelta(days=days)).replace(tzinfo=None)
    return to_utc(shifted, timezone)
