"""Template copy for each channel: the version that needs no AI and so never blocks.

Built only from the brief's own facts. The Instagram caption is shortened step by step
until it fits its limit, so even the fallback arrives within the rules.
"""

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from common.constants import ArtifactKind
from workflow.constraints import LIMITS


def when_text(brief: dict[str, Any], timezone: str) -> str:
    start: datetime = brief["starts_at"].astimezone(ZoneInfo(timezone))
    return f"{start:%a %d %b}, {start:%I:%M %p}".replace(" 0", " ")


def where_text(brief: dict[str, Any]) -> str:
    return brief.get("venue_text") or brief.get("online_link") or "online"


def template_copy(kind: ArtifactKind, brief: dict[str, Any], chapter: str, timezone: str) -> str:
    when, where = when_text(brief, timezone), where_text(brief)
    title, mentor = brief["title"], brief["mentor_text"]
    if kind is ArtifactKind.CAPTION_INSTAGRAM:
        limit = LIMITS[kind]
        for text in (
            f"{title} with {mentor}. {when}, {where}. Join us! #{chapter.replace(' ', '')}",
            f"{title} with {mentor}. {when}, {where}. Join us!",
            f"{title}. {when}, {where}.",
            f"{title}. {when}.",
        ):
            if len(text) <= limit:
                return text
        return title[:limit]
    audience = ", ".join(brief["target_departments"])
    if kind is ArtifactKind.MESSAGE_WHATSAPP:
        return (
            f"*{title}*\n{when}\n{where}\nWith {mentor}\nOpen to {audience} "
            f"(year {', '.join(brief['target_years'])}).\nSee you there! - {chapter}"
        )
    return (
        f"{chapter} is hosting {title} on {when} at {where}, led by {mentor}. "
        f"It is open to students of {audience}. We look forward to seeing you there."
    )
