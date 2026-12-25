"""The outbound log: one row per attempted send, keyed for idempotency.

Every outbound action goes through one interface (`workflow/outbound.py`) that
refuses an unapproved or stale version. This table is what makes a retry safe:
`idempotency_key` (`event_id:artifact_id:channel`, docs/workflow-engine.md) is
unique, so the same send can never be recorded twice. A dry run writes a row too,
with `dry_run` set and the payload that would have gone out, which is the stubbed
payload log the rehearsal procedure reads (docs/testing-strategy.md).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006_outbound_log"
down_revision: str | None = "0005_voided_and_published"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE outbound_log (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            chapter_id uuid NOT NULL REFERENCES chapters(id) ON DELETE RESTRICT,
            event_id uuid NOT NULL REFERENCES events(id) ON DELETE CASCADE,
            artifact_id uuid NOT NULL REFERENCES artifacts(id) ON DELETE CASCADE,
            channel text NOT NULL CHECK (length(btrim(channel)) > 0),
            idempotency_key text NOT NULL UNIQUE,
            status text NOT NULL CHECK (status IN ('pending', 'sent', 'failed')),
            dry_run boolean NOT NULL,
            payload jsonb NOT NULL DEFAULT '{}'::jsonb,
            error text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        );""")
    op.execute("CREATE INDEX outbound_log_chapter_id_idx ON outbound_log (chapter_id);")
    op.execute("CREATE INDEX outbound_log_event_id_idx ON outbound_log (event_id);")
    op.execute("ALTER TABLE outbound_log ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE outbound_log FORCE ROW LEVEL SECURITY;")
    # Read-only to the lead; only the outbound interface (the service) writes.
    op.execute("GRANT SELECT ON outbound_log TO authenticated;")
    op.execute("""
        CREATE POLICY outbound_log_select ON outbound_log FOR SELECT TO authenticated
        USING (chapter_id = current_chapter_id() AND is_lead());""")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS outbound_log CASCADE;")
