"""Support the stale-artifact flow: a `voided` approval and a `published_at` marker.

A brief change voids the approvals of everything built from the old brief
(docs/workflow-engine.md, Staleness). The approval row is kept, with who decided
and when, and its status becomes `voided`, so history shows both the original
decision and that it was undone. `published_at` records what has gone public and
cannot be recalled, which the confirmation screen must name (docs/ui-ux.md).

PostgreSQL cannot drop an enum value, so `downgrade` leaves `voided` in place.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005_voided_and_published"
down_revision: str | None = "0004_brief_history_on_create"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TYPE approval_status ADD VALUE IF NOT EXISTS 'voided';")
    op.execute("ALTER TABLE artifacts ADD COLUMN published_at timestamptz;")


def downgrade() -> None:
    op.execute("ALTER TABLE artifacts DROP COLUMN IF EXISTS published_at;")
