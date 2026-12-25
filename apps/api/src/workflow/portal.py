"""The values typed into the TinkerHub registration form, built by code from the brief.

No AI is involved: the portal is filled from the lead's own confirmed facts. The same
values back the manual fallback screen, so a lead can always copy them by hand.
The field names here are ours; the helper's config maps each one to a selector on the
real page, so a portal redesign changes a config file and not this code.
"""

from typing import Any
from zoneinfo import ZoneInfo

PORTAL_KEYS = (
    "title",
    "event_type",
    "date",
    "start_time",
    "end_time",
    "venue",
    "mentor",
    "audience",
    "description",
)
_LABELS = {
    "title": "Event title",
    "event_type": "Event type",
    "date": "Date",
    "start_time": "Start time",
    "end_time": "End time",
    "venue": "Venue or meeting link",
    "mentor": "Mentor",
    "audience": "Target audience",
    "description": "Description",
}


def label(key: str) -> str:
    return _LABELS.get(key, key.replace("_", " ").capitalize())


def portal_values(brief: dict[str, Any], timezone: str) -> dict[str, str]:
    zone = ZoneInfo(timezone)
    start = brief["starts_at"].astimezone(zone)
    end = brief["ends_at"].astimezone(zone) if brief.get("ends_at") else None
    return {
        "title": brief["title"],
        "event_type": brief["event_type"].replace("_", " ").title(),
        "date": f"{start:%Y-%m-%d}",
        "start_time": f"{start:%H:%M}",
        "end_time": f"{end:%H:%M}" if end else "",
        "venue": brief.get("venue_text") or brief.get("online_link") or "",
        "mentor": brief["mentor_text"],
        "audience": (
            f"{', '.join(brief['target_departments'])} - year {', '.join(brief['target_years'])}"
        ),
        "description": brief.get("description") or "",
    }
