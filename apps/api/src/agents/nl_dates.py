"""Turn "next Friday 3pm" into an instant. Code does this, never the model.

Deliberately small and strict: anything it cannot read unambiguously returns a
reason, and the command box asks the user instead of guessing
(docs/agents.md, hard rule 3).
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from common.dates import chapter_now, combine_local, next_weekday

_WEEKDAYS = {
    name: i
    for i, names in enumerate(
        [
            ("monday", "mon"),
            ("tuesday", "tue", "tues"),
            ("wednesday", "wed"),
            ("thursday", "thu", "thur", "thurs"),
            ("friday", "fri"),
            ("saturday", "sat"),
            ("sunday", "sun"),
        ]
    )
    for name in names
}
_TIME = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b|\b([01]?\d|2[0-3]):([0-5]\d)\b|\bnoon\b")
_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")


@dataclass(frozen=True)
class Resolved:
    starts_at: datetime | None  # aware, UTC
    problem: str | None = None


def _parse_time(text: str) -> time | None:
    match = _TIME.search(text)
    if not match:
        return None
    if match.group(0) == "noon":
        return time(12, 0)
    if match.group(3):
        hour, minute = int(match.group(1)), int(match.group(2) or 0)
        if not 1 <= hour <= 12 or minute > 59:
            return None
        return time(hour % 12 + (12 if match.group(3) == "pm" else 0), minute)
    return time(int(match.group(4)), int(match.group(5)))


def _parse_day(text: str, timezone: str, today: date) -> date | None:
    iso = _ISO.search(text)
    if iso:
        try:
            return date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
        except ValueError:
            return None
    words = re.findall(r"[a-z]+", text)
    if "tomorrow" in words:
        return today + timedelta(days=1)
    if "today" in words:
        return today
    for word in words:
        if word in _WEEKDAYS:
            return next_weekday(_WEEKDAYS[word], timezone, reference=today)
    return None


def resolve_date(
    text: str, timezone: str, *, base: datetime | None = None, now: datetime | None = None
) -> Resolved:
    """Resolve a phrase against the chapter's clock.

    `base` is the brief's current start. It lets a follow-up supply only the part
    that changes: "4pm" keeps the date, "Monday" keeps the time.
    """
    zone = ZoneInfo(timezone)
    current = (now or chapter_now(timezone)).astimezone(zone)
    lowered = text.lower()
    day = _parse_day(lowered, timezone, current.date())
    wall = _parse_time(lowered)
    local_base = base.astimezone(zone) if base else None
    if day is None and local_base is not None:
        day = local_base.date()
    if wall is None and local_base is not None:
        wall = local_base.time()
    if day is None:
        return Resolved(None, "I need a day: say a weekday, 'tomorrow' or a date like 2026-01-15.")
    if wall is None:
        return Resolved(None, "I need a time, for example 3pm.")
    moment = combine_local(day, wall, timezone)
    if moment <= current:
        return Resolved(None, "That moment has already passed.")
    return Resolved(moment)
