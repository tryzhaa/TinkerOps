"""Volunteer roles per event (docs/strategy.md, Stage 7).

A volunteer reaches their own assignments only through two SECURITY DEFINER functions, the
same pattern as `my_checklist()`: they see the event's title, date and venue and their own
role, never the brief or budget. The lead manages assignments through the API.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0012_volunteer_assignments"
down_revision: str | None = "0011_event_day_and_wrap_up"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ROLES = (
    "registration desk",
    "photography",
    "videography",
    "hosting support",
    "crowd management",
    "social media",
)


def upgrade() -> None:
    roles = ", ".join(f"'{r}'" for r in ROLES)
    op.execute(f"""
        CREATE TABLE volunteer_assignments (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            chapter_id uuid NOT NULL REFERENCES chapters(id) ON DELETE RESTRICT,
            event_id uuid NOT NULL REFERENCES events(id) ON DELETE CASCADE,
            user_id uuid NOT NULL REFERENCES profiles(user_id) ON DELETE CASCADE,
            role text NOT NULL CHECK (role IN ({roles})),
            status text NOT NULL DEFAULT 'assigned'
                CHECK (status IN ('assigned', 'accepted', 'declined')),
            responded_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (event_id, user_id, role)
        );""")
    op.execute(
        "CREATE INDEX volunteer_assignments_chapter_id_idx ON volunteer_assignments "
        "(chapter_id);"
    )
    op.execute("CREATE INDEX volunteer_assignments_user_idx ON volunteer_assignments (user_id);")
    op.execute("ALTER TABLE volunteer_assignments ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE volunteer_assignments FORCE ROW LEVEL SECURITY;")
    op.execute("GRANT SELECT ON volunteer_assignments TO authenticated;")
    op.execute("""
        CREATE POLICY volunteer_assignments_select_lead ON volunteer_assignments
        FOR SELECT TO authenticated USING (chapter_id = current_chapter_id() AND is_lead());""")
    op.execute("""
        CREATE FUNCTION my_assignments()
        RETURNS TABLE (id uuid, event_id uuid, event_title text, event_starts_at timestamptz,
                       venue text, role text, status text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
        AS $$
            SELECT a.id, a.event_id, e.title, e.starts_at,
                   coalesce(e.venue_text, e.online_link), a.role, a.status
            FROM volunteer_assignments a JOIN events e ON e.id = a.event_id
            WHERE a.user_id = auth.uid() AND a.chapter_id = current_chapter_id()
            ORDER BY e.starts_at, a.role;
        $$;""")
    op.execute("""
        CREATE FUNCTION respond_to_assignment(p_id uuid, p_accept boolean)
        RETURNS boolean
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp
        AS $$
        BEGIN
            UPDATE volunteer_assignments
            SET status = CASE WHEN p_accept THEN 'accepted' ELSE 'declined' END,
                responded_at = now()
            WHERE id = p_id AND user_id = auth.uid() AND chapter_id = current_chapter_id();
            RETURN FOUND;
        END $$;""")
    for fn in ("my_assignments()", "respond_to_assignment(uuid, boolean)"):
        op.execute(f"REVOKE ALL ON FUNCTION {fn} FROM PUBLIC;")
        op.execute(f"GRANT EXECUTE ON FUNCTION {fn} TO authenticated;")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS respond_to_assignment(uuid, boolean);")
    op.execute("DROP FUNCTION IF EXISTS my_assignments();")
    op.execute("DROP TABLE IF EXISTS volunteer_assignments;")
