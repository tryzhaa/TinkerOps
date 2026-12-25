"""Add `poster_brief` to the artifact kinds.

The poster specialist's choice (layout, colour, headline) is an artifact so the lead
approves it before three renders are spent on it, like every other agent output.
Postgres cannot drop an enum value, so the downgrade leaves it in place.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009_poster_brief_kind"
down_revision: str | None = "0008_brief_source"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TYPE artifact_kind ADD VALUE IF NOT EXISTS 'poster_brief'")


def downgrade() -> None:
    pass  # an unused enum value is harmless; Postgres has no DROP VALUE
