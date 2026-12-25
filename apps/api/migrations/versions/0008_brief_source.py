"""Record how a brief was first made: the plain form or the command box.

`event_brief_history.source` already allows both (docs/data-model.md), but the
creation trigger hardcoded 'form'. The creator now sets the transaction-local
setting `app.brief_source` before inserting; anything else falls back to 'form',
so an unexpected value can never be written.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008_brief_source"
down_revision: str | None = "0007_checklist_support"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BODY = """
        CREATE OR REPLACE FUNCTION events_record_first_version() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp
        AS $$
        DECLARE
            src text := coalesce(nullif(current_setting('app.brief_source', true), ''), 'form');
        BEGIN
            IF src NOT IN ('command_box', 'form') THEN src := 'form'; END IF;
            INSERT INTO event_brief_history (chapter_id, event_id, version, changes, source)
            VALUES (NEW.chapter_id, NEW.id, NEW.brief_version,
                    jsonb_build_object(
                        'title', NEW.title, 'event_type', NEW.event_type,
                        'starts_at', NEW.starts_at, 'ends_at', NEW.ends_at,
                        'mode', NEW.mode, 'venue_text', NEW.venue_text,
                        'online_link', NEW.online_link, 'mentor_text', NEW.mentor_text,
                        'target_departments', NEW.target_departments,
                        'target_years', NEW.target_years,
                        'budget_amount', NEW.budget_amount),
                    src);
            RETURN NEW;
        END $$;"""


def upgrade() -> None:
    op.execute(_BODY)


def downgrade() -> None:
    op.execute(
        _BODY.replace(
            "src text := coalesce(nullif(current_setting('app.brief_source', true), ''), 'form');",
            "src text := 'form';",
        )
    )
