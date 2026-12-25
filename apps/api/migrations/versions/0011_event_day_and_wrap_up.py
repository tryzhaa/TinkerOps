"""Fields the event-day and wrap-up stages need on `events`.

- `feedback_token`: the unguessable part of the public feedback link. Whoever has the
  link may leave one anonymous response; the link grants nothing else.
- `actual_spend`: what was really spent, entered by the lead, to reconcile against the
  planned `budget_amount` in the event report.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0011_event_day_and_wrap_up"
down_revision: str | None = "0010_ai_calls"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE events ADD COLUMN feedback_token text NOT NULL "
        "DEFAULT replace(gen_random_uuid()::text || gen_random_uuid()::text, '-', '');"
    )
    op.execute("CREATE UNIQUE INDEX events_feedback_token_key ON events (feedback_token);")
    op.execute(
        "ALTER TABLE events ADD COLUMN actual_spend numeric(12, 2) "
        "CHECK (actual_spend IS NULL OR actual_spend >= 0);"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE events DROP COLUMN actual_spend;")
    op.execute("DROP INDEX events_feedback_token_key;")
    op.execute("ALTER TABLE events DROP COLUMN feedback_token;")
