"""Foundation: chapters, profiles, and the row-level security boundary.

Revision ID: 0001_foundation
Revises:
Create Date: 2026-10-06

RLS is built here rather than retrofitted, because a policy mistake added later
fails silently: the app keeps working and student data becomes readable by the
wrong role with nothing in the logs (docs/implementation-plan.md).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001_foundation"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# docs/data-model.md, decided 2026-10-05. A single chapter in month one; the id
# is fixed rather than generated so tests and production agree on it. A chapter
# id is not a secret.
CHAPTER_ID = "00000000-0000-0000-0000-000000000001"


def upgrade() -> None:
    _create_auth_shim()
    _create_roles()
    _create_tables()
    _create_session_helpers()
    _create_updated_at_trigger()
    _enable_rls()
    _seed_chapter()


def _create_auth_shim() -> None:
    """Provide `auth.uid()` locally without overriding Supabase's own.

    Supabase ships `auth.uid()`. Docker Postgres in CI does not, and the RLS
    suite cannot be meaningfully tested against a different function than
    production uses, so the shim is created only when absent.
    """
    op.execute("CREATE SCHEMA IF NOT EXISTS auth;")
    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_proc p
                JOIN pg_namespace n ON n.oid = p.pronamespace
                WHERE n.nspname = 'auth' AND p.proname = 'uid'
            ) THEN
                CREATE FUNCTION auth.uid() RETURNS uuid
                LANGUAGE sql STABLE
                AS $fn$
                    SELECT nullif(
                        current_setting('request.jwt.claim.sub', true), ''
                    )::uuid;
                $fn$;
            END IF;
        END $$;
        """)


def _create_roles() -> None:
    """Create the `authenticated` role when absent, as Supabase defines it.

    Policies are granted to this role so the local suite exercises the same
    grants production does. Superusers bypass RLS entirely, which is why the
    RLS suite must connect as this role and never as the owner.
    """
    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                CREATE ROLE authenticated NOLOGIN NOBYPASSRLS;
            END IF;
        END $$;
        """)
    op.execute("GRANT USAGE ON SCHEMA public TO authenticated;")
    op.execute("GRANT USAGE ON SCHEMA auth TO authenticated;")


def _create_tables() -> None:
    op.execute("CREATE TYPE user_role AS ENUM ('lead', 'core', 'volunteer');")

    op.create_table(
        "chapters",
        sa.Column("id", sa.UUID(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("name", sa.Text(), nullable=False),
        # Decided 2026-10-05. Load-bearing: every timestamptz is stored UTC, so a
        # wall-clock time cannot become an instant without this.
        sa.Column("timezone", sa.Text(), nullable=False, server_default="Asia/Kolkata"),
        # Presentation only: the symbol and format for budget_amount.
        sa.Column("currency", sa.Text(), nullable=False, server_default="INR"),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    # A timezone that Postgres cannot resolve would silently break every date.
    op.execute("""
        ALTER TABLE chapters ADD CONSTRAINT chapters_timezone_valid
        CHECK (now() AT TIME ZONE timezone IS NOT NULL);
        """)

    op.create_table(
        "profiles",
        sa.Column("user_id", sa.UUID(), primary_key=True),
        sa.Column(
            "chapter_id",
            sa.UUID(),
            sa.ForeignKey("chapters.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column(
            "role",
            sa.Enum("lead", "core", "volunteer", name="user_role", create_type=False),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("deleted_at", sa.TIMESTAMP(timezone=True), nullable=True),
    )
    op.create_index("profiles_chapter_id_idx", "profiles", ["chapter_id"])
    op.create_index("profiles_email_key", "profiles", ["email"], unique=True)


def _create_session_helpers() -> None:
    """Session helpers used by every policy.

    SECURITY DEFINER is required, not a shortcut: a policy on `profiles` that
    itself reads `profiles` recurses forever. Defining these as the owner reads
    the row without re-entering RLS. `search_path` is pinned because a
    SECURITY DEFINER function with a mutable search_path is a privilege-
    escalation hole.
    """
    op.execute("""
        CREATE FUNCTION current_chapter_id() RETURNS uuid
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
        AS $$
            SELECT chapter_id FROM profiles
            WHERE user_id = auth.uid() AND deleted_at IS NULL;
        $$;
        """)
    op.execute("""
        CREATE FUNCTION current_user_role() RETURNS user_role
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
        AS $$
            SELECT role FROM profiles
            WHERE user_id = auth.uid() AND deleted_at IS NULL;
        $$;
        """)
    op.execute("""
        CREATE FUNCTION is_lead() RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
        AS $$ SELECT current_user_role() = 'lead'; $$;
        """)
    for fn in ("current_chapter_id()", "current_user_role()", "is_lead()"):
        op.execute(f"GRANT EXECUTE ON FUNCTION {fn} TO authenticated;")


def _create_updated_at_trigger() -> None:
    op.execute("""
        CREATE FUNCTION set_updated_at() RETURNS trigger
        LANGUAGE plpgsql SET search_path = public, pg_temp
        AS $$
        BEGIN
            NEW.updated_at = now();
            RETURN NEW;
        END $$;
        """)
    for table in ("chapters", "profiles"):
        op.execute(f"""
            CREATE TRIGGER {table}_set_updated_at
            BEFORE UPDATE ON {table}
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();
            """)


def _enable_rls() -> None:
    """Chapter isolation first, then role permissions.

    FORCE ROW LEVEL SECURITY is set so the table owner is subject to its own
    policies too. Without it, anything connecting as the owner silently sees
    everything, which is exactly the failure RLS is here to prevent.
    """
    for table in ("chapters", "profiles"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON {table} TO authenticated;")

    # chapters: everyone in the chapter reads it; only the lead changes it.
    op.execute("""
        CREATE POLICY chapters_select_own ON chapters
        FOR SELECT TO authenticated
        USING (id = current_chapter_id());
        """)
    op.execute("""
        CREATE POLICY chapters_update_lead ON chapters
        FOR UPDATE TO authenticated
        USING (id = current_chapter_id() AND is_lead())
        WITH CHECK (id = current_chapter_id() AND is_lead());
        """)

    # profiles: readable across the chapter, because checklist items show their
    # owner's name (docs/ui-ux.md). Only the lead adds or changes people, and
    # role is set by the lead (docs/roles-permissions.md). No DELETE policy:
    # removing a user reassigns their items instead, so deletion stays denied.
    op.execute("""
        CREATE POLICY profiles_select_chapter ON profiles
        FOR SELECT TO authenticated
        USING (chapter_id = current_chapter_id() AND deleted_at IS NULL);
        """)
    op.execute("""
        CREATE POLICY profiles_insert_lead ON profiles
        FOR INSERT TO authenticated
        WITH CHECK (chapter_id = current_chapter_id() AND is_lead());
        """)
    op.execute("""
        CREATE POLICY profiles_update_lead ON profiles
        FOR UPDATE TO authenticated
        USING (chapter_id = current_chapter_id() AND is_lead())
        WITH CHECK (chapter_id = current_chapter_id() AND is_lead());
        """)


def _seed_chapter() -> None:
    """The single chapter row. Values decided 2026-10-05."""
    op.execute(sa.text("""
            INSERT INTO chapters (id, name, timezone, currency)
            VALUES (CAST(:id AS uuid), 'TinkerHub Chapter', 'Asia/Kolkata', 'INR')
            ON CONFLICT (id) DO NOTHING;
            """).bindparams(id=CHAPTER_ID))


def downgrade() -> None:
    # Forward-only in production (docs/deployment-ops.md); this exists for local
    # development only.
    for table in ("profiles", "chapters"):
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE;")
    op.execute("DROP FUNCTION IF EXISTS is_lead();")
    op.execute("DROP FUNCTION IF EXISTS current_user_role();")
    op.execute("DROP FUNCTION IF EXISTS current_chapter_id();")
    op.execute("DROP FUNCTION IF EXISTS set_updated_at();")
    op.execute("DROP TYPE IF EXISTS user_role;")
