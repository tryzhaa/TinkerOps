"""Checklist support: due dates that follow the event, an audit trail, a safe volunteer read.

* `offset_days` remembers how many local days before the event an item is due, so
  moving the event can move the due dates. A null offset means the lead set the date
  by hand, and it is left alone.
* An audit trigger attributes every edit to whoever made it, whichever path they used
  (docs/roles-permissions.md: every edit is attributed). It records which columns
  changed, never the note's text, which may name people.
* `my_checklist()` is how a volunteer or core member sees their own items with the
  event's title and date. Volunteers cannot read `events` (it holds the budget), so
  this function exposes exactly those two columns and nothing else of the event.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0007_checklist_support"
down_revision: str | None = "0006_outbound_log"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE checklist_items "
        "ADD COLUMN offset_days integer CHECK (offset_days IS NULL OR offset_days >= 0);"
    )
    # Only the lead moves an item's date, so only the lead may change its offset.
    op.execute("""
        CREATE OR REPLACE FUNCTION checklist_items_non_lead_columns() RETURNS trigger
        LANGUAGE plpgsql SET search_path = public, pg_temp
        AS $$
        BEGIN
            IF NOT is_lead() AND (
                NEW.label IS DISTINCT FROM OLD.label
                OR NEW.owner_id IS DISTINCT FROM OLD.owner_id
                OR NEW.due_at IS DISTINCT FROM OLD.due_at
                OR NEW.offset_days IS DISTINCT FROM OLD.offset_days
                OR NEW.event_id IS DISTINCT FROM OLD.event_id
                OR NEW.chapter_id IS DISTINCT FROM OLD.chapter_id) THEN
                RAISE EXCEPTION 'only the lead can reassign or reschedule a checklist item';
            END IF;
            RETURN NEW;
        END $$;""")

    op.execute("""
        CREATE FUNCTION checklist_items_audit() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp
        AS $$
        DECLARE
            changed text[] := ARRAY[]::text[];
        BEGIN
            IF NEW.done IS DISTINCT FROM OLD.done THEN
                changed := array_append(changed, 'done');
            END IF;
            IF NEW.note IS DISTINCT FROM OLD.note THEN
                changed := array_append(changed, 'note');
            END IF;
            IF NEW.owner_id IS DISTINCT FROM OLD.owner_id THEN
                changed := array_append(changed, 'owner');
            END IF;
            IF NEW.due_at IS DISTINCT FROM OLD.due_at THEN
                changed := array_append(changed, 'due');
            END IF;
            IF cardinality(changed) > 0 THEN
                INSERT INTO audit_log (chapter_id, actor_id, action, entity, entity_id, details)
                VALUES (NEW.chapter_id, auth.uid(), 'checklist.edit', 'checklist_item', NEW.id,
                        jsonb_build_object('fields', to_jsonb(changed), 'done', NEW.done));
            END IF;
            RETURN NEW;
        END $$;""")
    op.execute("REVOKE ALL ON FUNCTION checklist_items_audit() FROM PUBLIC;")
    op.execute("""
        CREATE TRIGGER checklist_items_audit AFTER UPDATE ON checklist_items
        FOR EACH ROW EXECUTE FUNCTION checklist_items_audit();""")

    op.execute("""
        CREATE FUNCTION my_checklist()
        RETURNS TABLE (id uuid, event_id uuid, event_title text, event_starts_at timestamptz,
                       label text, due_at timestamptz, done boolean, note text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
        AS $$
            SELECT i.id, i.event_id, e.title, e.starts_at, i.label, i.due_at, i.done, i.note
            FROM checklist_items i JOIN events e ON e.id = i.event_id
            WHERE i.owner_id = auth.uid() AND i.chapter_id = current_chapter_id()
            ORDER BY i.done, i.due_at NULLS LAST, i.label
        $$;""")
    op.execute("REVOKE ALL ON FUNCTION my_checklist() FROM PUBLIC;")
    op.execute("GRANT EXECUTE ON FUNCTION my_checklist() TO authenticated;")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS my_checklist();")
    op.execute("DROP TRIGGER IF EXISTS checklist_items_audit ON checklist_items;")
    op.execute("DROP FUNCTION IF EXISTS checklist_items_audit();")
    op.execute("ALTER TABLE checklist_items DROP COLUMN IF EXISTS offset_days;")
