"""Chapter-level constants and enumerations shared across apps.

Values that belong to a chapter row rather than to code live in the database
(see docs/data-model.md). The defaults here exist only for migrations, tests
and local development.
"""

from enum import StrEnum

# docs/data-model.md: decided 2026-10-05. Stored on the chapters row, not read
# from the server locale, because they are per-chapter by design.
DEFAULT_CHAPTER_TIMEZONE = "Asia/Kolkata"
DEFAULT_CHAPTER_CURRENCY = "INR"


class Role(StrEnum):
    """Roles from docs/roles-permissions.md. The lead is the only approver."""

    LEAD = "lead"
    CORE = "core"
    VOLUNTEER = "volunteer"


class EventMode(StrEnum):
    """Offline events need institutional approval (stage 0); online events skip it."""

    OFFLINE = "offline"
    ONLINE = "online"


class EventType(StrEnum):
    """Hackathons are excluded from month one (docs/data-model.md)."""

    STUDY_JAM = "study_jam"
    WORKSHOP = "workshop"
    TALK = "talk"


class EventStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    CANCELLED = "cancelled"
    COMPLETED = "completed"


class ArtifactKind(StrEnum):
    """`PLAN` is the proposed task graph; see docs/workflow-engine.md Planning."""

    PLAN = "plan"
    LETTER_TEXT = "letter_text"
    LETTER_PDF = "letter_pdf"
    POSTER_BRIEF = "poster_brief"
    POSTER_FEED = "poster_feed"
    POSTER_STORY = "poster_story"
    POSTER_WHATSAPP = "poster_whatsapp"
    CAPTION_INSTAGRAM = "caption_instagram"
    MESSAGE_WHATSAPP = "message_whatsapp"
    POST_LINKEDIN = "post_linkedin"
    PORTAL_VALUES = "portal_values"


class ArtifactSource(StrEnum):
    """For a PLAN artifact, whether the planner proposed it or the fallback made it."""

    AGENT = "agent"
    RULE = "rule"
    USER = "user"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    CHANGES_REQUESTED = "changes_requested"
    REJECTED = "rejected"
