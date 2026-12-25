"""One row per agent task, for approval, fallback and latency metrics.

Holds no prompt or output text: the task type, the prompt version, whether the model
(rather than the template fallback) produced the draft, and how long the task took.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0010_ai_calls"
down_revision: str | None = "0009_poster_brief_kind"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE ai_calls (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            chapter_id uuid NOT NULL REFERENCES chapters(id) ON DELETE RESTRICT,
            event_id uuid NOT NULL REFERENCES events(id) ON DELETE CASCADE,
            task_type text NOT NULL,
            prompt_version text,
            used_ai boolean NOT NULL,
            latency_ms integer NOT NULL CHECK (latency_ms >= 0),
            created_at timestamptz NOT NULL DEFAULT now()
        );""")
    op.execute("CREATE INDEX ai_calls_chapter_id_idx ON ai_calls (chapter_id);")
    op.execute("ALTER TABLE ai_calls ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE ai_calls FORCE ROW LEVEL SECURITY;")
    op.execute("GRANT SELECT ON ai_calls TO authenticated;")
    op.execute("""
        CREATE POLICY ai_calls_select ON ai_calls FOR SELECT TO authenticated
        USING (chapter_id = current_chapter_id() AND is_lead());""")


def downgrade() -> None:
    op.execute("DROP TABLE ai_calls;")
