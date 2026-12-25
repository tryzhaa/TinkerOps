"""A brief in progress, carried between command-box turns and into the plain form.

The draft travels in the page, so it is data from the browser: nothing here is
trusted. Creating an event always re-validates it through `parse_brief`, the same
code the plain form uses.
"""

import json
from datetime import datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

MAX_DRAFT_BYTES = 8000
_LISTS = ("target_departments", "target_years")
_TIMES = ("starts_at", "ends_at")


def dump(brief: dict[str, Any]) -> str:
    return json.dumps(brief, default=lambda v: v.isoformat() if isinstance(v, datetime) else str(v))


def load(raw: str) -> dict[str, Any]:
    """Parse a draft from the page. Anything malformed is an empty draft, not an error."""
    if not raw or len(raw) > MAX_DRAFT_BYTES:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, Any] = {}
    for key, value in data.items():
        if key in _TIMES:
            try:
                out[key] = datetime.fromisoformat(str(value))
            except ValueError:
                continue
        elif key == "budget_amount":
            try:
                out[key] = Decimal(str(value))
            except ArithmeticError:
                continue
        elif key in _LISTS:
            if isinstance(value, list):
                out[key] = [str(v) for v in value]
        elif isinstance(value, str):
            out[key] = value
    return out


def form_values(brief: dict[str, Any], timezone: str) -> dict[str, str]:
    """The plain form's fields, filled from a draft (for confirm and for fallback)."""
    zone = ZoneInfo(timezone)
    start = brief["starts_at"].astimezone(zone) if brief.get("starts_at") else None
    end = brief["ends_at"].astimezone(zone) if brief.get("ends_at") else None
    return {
        "title": brief.get("title", ""),
        "event_type": brief.get("event_type", ""),
        "mode": brief.get("mode", ""),
        "date": f"{start:%Y-%m-%d}" if start else "",
        "start_time": f"{start:%H:%M}" if start else "",
        "end_time": f"{end:%H:%M}" if end else "",
        "venue": brief.get("venue_text", ""),
        "online_link": brief.get("online_link", ""),
        "mentor": brief.get("mentor_text", ""),
        "departments": ", ".join(brief.get("target_departments", [])),
        "years": ", ".join(brief.get("target_years", [])),
        "budget": str(brief["budget_amount"]) if "budget_amount" in brief else "",
        "description": brief.get("description", ""),
    }
