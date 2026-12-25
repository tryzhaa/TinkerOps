"""The sign-in allowlist and the function that turns an allowlisted email into a profile.

Revision ID: 0003_allowlist_sign_in
Revises: 0002_month_one_tables
Create Date: 2026-12-22

docs/roles-permissions.md: the lead maintains a list of emails; a person who signs in
with Google and matches it gets their role automatically; anyone else gets nothing.

A new user has no profile yet, so no RLS policy can let them create one. The function
below is SECURITY DEFINER for that reason, and it is the ONLY way a profile comes
into being from a user path. It takes the role from the allowlist, never from the
caller, so nobody can choose their own role.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003_allowlist_sign_in"
down_revision: str | None = "0002_month_one_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE allowlist (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            chapter_id uuid NOT NULL REFERENCES chapters(id) ON DELETE RESTRICT,
            email text NOT NULL CHECK (email = lower(btrim(email)) AND position('@' in email) > 1),
            role user_role NOT NULL,
            display_name text,
            created_at timestamptz NOT NULL DEFAULT now(),
            -- One entry per address, whatever its capitalisation was when typed.
            UNIQUE (email)
        );""")
    op.execute("CREATE INDEX allowlist_chapter_id_idx ON allowlist (chapter_id);")
    op.execute("ALTER TABLE allowlist ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE allowlist FORCE ROW LEVEL SECURITY;")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON allowlist TO authenticated;")
    for action, clause in (
        ("SELECT", "USING (chapter_id = current_chapter_id() AND is_lead())"),
        (
            "INSERT",
            "WITH CHECK (chapter_id = current_chapter_id() AND is_lead())",
        ),
        (
            "UPDATE",
            "USING (chapter_id = current_chapter_id() AND is_lead()) "
            "WITH CHECK (chapter_id = current_chapter_id() AND is_lead())",
        ),
        ("DELETE", "USING (chapter_id = current_chapter_id() AND is_lead())"),
    ):
        op.execute(
            f"CREATE POLICY allowlist_{action.lower()} ON allowlist "
            f"FOR {action} TO authenticated {clause};"
        )

    # The caller's email comes from their signed JWT, never from an argument, so it
    # cannot be spoofed by passing someone else's address.
    op.execute("""
        CREATE FUNCTION sign_in_profile() RETURNS profiles
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp
        AS $$
        DECLARE
            uid uuid := auth.uid();
            jwt_email text := lower(btrim(coalesce(
                nullif(current_setting('request.jwt.claim.email', true), ''), '')));
            entry allowlist;
            result profiles;
        BEGIN
            IF uid IS NULL THEN
                RAISE EXCEPTION 'not signed in' USING ERRCODE = '28000';
            END IF;

            SELECT * INTO result FROM profiles WHERE user_id = uid AND deleted_at IS NULL;
            IF FOUND THEN
                RETURN result;
            END IF;

            SELECT * INTO entry FROM allowlist WHERE email = jwt_email;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'this account is not on the allowlist' USING ERRCODE = '42501';
            END IF;

            INSERT INTO profiles (user_id, chapter_id, display_name, email, role)
            VALUES (uid, entry.chapter_id,
                    coalesce(entry.display_name, split_part(entry.email, '@', 1)),
                    entry.email, entry.role)
            RETURNING * INTO result;
            RETURN result;
        END $$;""")
    op.execute("REVOKE ALL ON FUNCTION sign_in_profile() FROM PUBLIC;")
    op.execute("GRANT EXECUTE ON FUNCTION sign_in_profile() TO authenticated;")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS sign_in_profile();")
    op.execute("DROP TABLE IF EXISTS allowlist CASCADE;")
