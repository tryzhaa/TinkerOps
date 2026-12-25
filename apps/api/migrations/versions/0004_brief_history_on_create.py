"""Record version 1 of the brief when an event is created.

`event_brief_history` is read-only to signed-in users, so history cannot be
written by the app acting as the user. A trigger writes it instead, which also
means no code path can create an event without its first history row.

Only creation is covered here. Recording later versions belongs with the brief
editor (week 2), where the source ('command_box' or 'edit') is known.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004_brief_history_on_create"
down_revision: str | None = "0003_allowlist_sign_in"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION events_record_first_version() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp
        AS $$
        BEGIN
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
                    'form');
            RETURN NEW;
        END $$;""")
    op.execute("REVOKE ALL ON FUNCTION events_record_first_version() FROM PUBLIC;")
    op.execute("""
        CREATE TRIGGER events_record_first_version AFTER INSERT ON events
        FOR EACH ROW EXECUTE FUNCTION events_record_first_version();""")


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS events_record_first_version ON events;")
    op.execute("DROP FUNCTION IF EXISTS events_record_first_version();")
