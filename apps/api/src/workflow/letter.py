"""The Stage 0 principal-request letter (docs/agents.md; Week 3 of the plan).

The base letter is a fixed template filled from the brief: no AI call, so it works
with the free tier exhausted. An AI specialist is used only to word extra details
the lead states, and its output goes into one marked slot. Everything else in the
letter is the lead's own facts, in the order a principal expects them.
"""

from datetime import datetime
from html import escape
from typing import Any
from zoneinfo import ZoneInfo

TEMPLATE_ID = "principal-request-v1"
EXTRA_MAX_CHARS = 600


def _when(brief: dict[str, Any], zone: ZoneInfo) -> str:
    start: datetime = brief["starts_at"].astimezone(zone)
    text = f"{start:%A, %d %B %Y} at {start:%I:%M %p}".replace(" 0", " ")
    if brief.get("ends_at"):
        end = brief["ends_at"].astimezone(zone)
        text += f" to {end:%I:%M %p}".replace(" 0", " ")
    return text


def base_letter(
    brief: dict[str, Any], chapter_name: str, timezone: str, extra: str | None = None
) -> str:
    """Fill the template. `extra` is already-worded text for the extra-details slot."""
    zone = ZoneInfo(timezone)
    audience = f"{', '.join(brief['target_departments'])} (year {', '.join(brief['target_years'])})"
    lines = [
        "To,",
        "The Principal",
        "",
        f"Subject: Request for permission to conduct {brief['title']}",
        "",
        "Respected Sir/Madam,",
        "",
        f"{chapter_name} requests your kind permission to conduct a "
        f"{brief['event_type'].replace('_', ' ')} titled “{brief['title']}” "
        f"on {_when(brief, zone)} at {brief.get('venue_text') or 'the venue to be confirmed'}.",
        "",
        f"The session will be led by {brief['mentor_text']} and is intended for students of "
        f"{audience}.",
    ]
    if extra and extra.strip():
        lines += ["", extra.strip()]
    lines += [
        "",
        "We request your approval and any support you can offer for the arrangements.",
        "",
        "Thank you for your time and consideration.",
        "",
        "Yours sincerely,",
        f"The Lead, {chapter_name}",
    ]
    return "\n".join(lines)


def letter_html(text: str, chapter_name: str) -> str:
    """The letter on an A4 page, ready for the helper to render to PDF."""
    paragraphs = "".join(
        f"<p>{escape(block).replace(chr(10), '<br>')}</p>"
        for block in text.split("\n\n")
        if block.strip()
    )
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
@page {{ size: A4; margin: 25mm 22mm; }}
body {{ font: 12pt/1.55 Georgia, 'Times New Roman', serif; color: #111; }}
header {{ border-bottom: 2px solid #111; margin-bottom: 14mm; padding-bottom: 3mm;
  font: 600 14pt system-ui, sans-serif; letter-spacing: .02em; }}
p {{ margin: 0 0 6mm; }}
</style></head><body><header>{escape(chapter_name)}</header>{paragraphs}</body></html>"""
