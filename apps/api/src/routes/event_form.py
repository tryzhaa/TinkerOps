"""Validation for the plain create-event form (docs/data-model.md, `events`).

Pure code, no database: the form's text fields become a typed brief or a list of
human-readable problems. Dates are resolved here, in code, against the chapter's
time zone - never by a model (docs/agents.md, hard rule 3).
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

EVENT_TYPES = ("study_jam", "workshop", "talk")
MODES = ("offline", "online")


@dataclass(frozen=True)
class Brief:
    title: str
    event_type: str
    mode: str
    starts_at: datetime
    ends_at: datetime | None
    venue_text: str | None
    online_link: str | None
    mentor_text: str
    target_departments: list[str]
    target_years: list[str]
    budget_amount: Decimal
    description: str | None


def _split(value: str) -> list[str]:
    seen: list[str] = []
    for part in value.replace("\n", ",").split(","):
        item = part.strip()
        if item and item not in seen:
            seen.append(item)
    return seen


def _moment(date: str, time: str, zone: ZoneInfo) -> datetime | None:
    try:
        return datetime.fromisoformat(f"{date.strip()}T{time.strip()}").replace(tzinfo=zone)
    except ValueError:
        return None


def parse_brief(
    fields: dict[str, str],
    timezone: str,
    now: datetime | None = None,
    keep_start: datetime | None = None,
) -> tuple[Brief | None, list[str]]:
    """Return the brief, or None with every problem found (not just the first).

    `keep_start` is an existing event's start: leaving it unchanged is fine even if
    it is now in the past, so a late edit to another field is not blocked.
    """
    problems: list[str] = []

    def get(name: str) -> str:
        return (fields.get(name) or "").strip()

    title = get("title")
    if not title:
        problems.append("Give the event a title.")

    event_type = get("event_type")
    if event_type not in EVENT_TYPES:
        problems.append("Choose an event type from the list.")

    mode = get("mode")
    if mode not in MODES:
        problems.append("Choose offline or online.")

    zone = ZoneInfo(timezone)
    starts_at = _moment(get("date"), get("start_time"), zone)
    if starts_at is None:
        problems.append("Enter a start date and time.")
    elif starts_at < (now or datetime.now(UTC)) and starts_at != keep_start:
        problems.append("The start is in the past.")

    ends_at = None
    if get("end_time"):
        ends_at = _moment(get("date"), get("end_time"), zone)
        if ends_at is None:
            problems.append("The end time is not a valid time.")
        elif starts_at is not None and ends_at <= starts_at:
            problems.append("The end must be after the start.")

    venue = get("venue") or None
    link = get("online_link") or None
    if mode == "offline":
        if venue is None:
            problems.append("An offline event needs a venue.")
        link = None
    elif mode == "online":
        parsed = urlparse(link or "")
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            problems.append("An online event needs a meeting link starting with https://.")
        venue = None

    mentor = get("mentor")
    if not mentor:
        problems.append("Name the mentor.")

    departments = _split(get("departments"))
    if not departments:
        problems.append("List at least one target department.")
    years = _split(get("years"))
    if not years:
        problems.append("List at least one target year.")

    budget = Decimal(0)
    try:
        budget = Decimal(get("budget"))
        if budget < 0 or not budget.is_finite():
            raise InvalidOperation
    except InvalidOperation:
        problems.append("Enter the budget as a number, 0 or more (use 0 for none).")

    if problems or starts_at is None:
        return None, problems
    return (
        Brief(
            title=title,
            event_type=event_type,
            mode=mode,
            starts_at=starts_at.astimezone(UTC),
            ends_at=ends_at.astimezone(UTC) if ends_at else None,
            venue_text=venue,
            online_link=link,
            mentor_text=mentor,
            target_departments=departments,
            target_years=years,
            budget_amount=budget,
            description=get("description") or None,
        ),
        [],
    )
