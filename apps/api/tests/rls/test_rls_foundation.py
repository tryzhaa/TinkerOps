"""Row-level security suite for the foundation tables.

This is the one failure that cannot be walked back, and it fails silently: the
app keeps working while data becomes readable by the wrong role. So the suite
asserts the negative cases - what each role *cannot* see or do - rather than
only the happy path (docs/testing-strategy.md).

Every test here runs as `authenticated` via `acting_as`. A test that forgets to
would connect as the owner and pass vacuously, which is why
`test_the_harness_itself_enforces_rls` exists.
"""

import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Connection

from common.constants import Role
from tests.conftest import CHAPTER_ID, acting_as, make_chapter, make_profile

pytestmark = [pytest.mark.integration, pytest.mark.rls]

ALL_ROLES = list(Role)


def _count(connection: Connection, table: str) -> int:
    return connection.execute(sa.text(f"SELECT count(*) FROM {table}")).scalar_one()


class TestHarness:
    """If these fail, every other test in this file is meaningless."""

    def test_the_harness_itself_enforces_rls(self, db: Connection) -> None:
        """As `authenticated` with no profile, nothing is visible."""
        stranger = uuid.uuid4()
        with acting_as(db, stranger) as connection:
            assert _count(connection, "profiles") == 0
            assert _count(connection, "chapters") == 0

    def test_the_owner_sees_rows_so_the_fixtures_work(self, db: Connection) -> None:
        make_profile(db, Role.LEAD)
        assert _count(db, "profiles") >= 1

    def test_authenticated_cannot_bypass_rls(self, db: Connection) -> None:
        with acting_as(db, uuid.uuid4()) as connection:
            bypasses = connection.execute(
                sa.text("SELECT rolbypassrls FROM pg_roles WHERE rolname = current_user")
            ).scalar_one()
            assert bypasses is False

    def test_tables_force_rls_so_the_owner_is_not_exempt(self, db: Connection) -> None:
        rows = db.execute(sa.text("""
                SELECT relname, relrowsecurity, relforcerowsecurity
                FROM pg_class WHERE relname IN ('chapters', 'profiles')
                """)).all()
        assert len(rows) == 2
        for name, enabled, forced in rows:
            assert enabled, f"{name} has RLS disabled"
            assert forced, f"{name} does not force RLS on its owner"


class TestChapterIsolation:
    """Every table carries chapter_id; a second chapter must be invisible."""

    @pytest.mark.parametrize("role", ALL_ROLES)
    def test_a_member_sees_only_their_own_chapter(self, db: Connection, role: Role) -> None:
        other_chapter = make_chapter(db)
        make_profile(db, Role.LEAD, chapter_id=other_chapter, name="Other Lead")
        member = make_profile(db, role)

        with acting_as(db, member) as connection:
            visible = connection.execute(sa.text("SELECT id FROM chapters")).scalars().all()
            assert visible == [CHAPTER_ID]

    @pytest.mark.parametrize("role", ALL_ROLES)
    def test_a_member_cannot_see_people_from_another_chapter(
        self, db: Connection, role: Role
    ) -> None:
        other_chapter = make_chapter(db)
        outsider = make_profile(db, Role.CORE, chapter_id=other_chapter, name="Outsider")
        member = make_profile(db, role)

        with acting_as(db, member) as connection:
            visible = connection.execute(sa.text("SELECT user_id FROM profiles")).scalars().all()
            assert outsider not in visible

    def test_a_lead_cannot_add_a_person_to_another_chapter(self, db: Connection) -> None:
        other_chapter = make_chapter(db)
        lead = make_profile(db, Role.LEAD)

        with acting_as(db, lead) as connection, pytest.raises(sa.exc.ProgrammingError):
            connection.execute(
                sa.text("""
                    INSERT INTO profiles (user_id, chapter_id, display_name, email, role)
                    VALUES (:uid, :cid, 'Smuggled', 'smuggled@test.invalid', 'core')
                    """),
                {"uid": uuid.uuid4(), "cid": other_chapter},
            )


class TestProfileWrites:
    """Role is set by the lead; nobody promotes themselves."""

    @pytest.mark.parametrize("role", [Role.CORE, Role.VOLUNTEER])
    def test_a_non_lead_cannot_add_a_person(self, db: Connection, role: Role) -> None:
        member = make_profile(db, role)
        with acting_as(db, member) as connection, pytest.raises(sa.exc.ProgrammingError):
            connection.execute(
                sa.text("""
                    INSERT INTO profiles (user_id, chapter_id, display_name, email, role)
                    VALUES (:uid, :cid, 'Invited', 'invited@test.invalid', 'volunteer')
                    """),
                {"uid": uuid.uuid4(), "cid": CHAPTER_ID},
            )

    @pytest.mark.parametrize("role", [Role.CORE, Role.VOLUNTEER])
    def test_a_non_lead_cannot_promote_themselves(self, db: Connection, role: Role) -> None:
        member = make_profile(db, role)
        with acting_as(db, member) as connection:
            connection.execute(
                sa.text("UPDATE profiles SET role = 'lead' WHERE user_id = :uid"),
                {"uid": member},
            )
        after = db.execute(
            sa.text("SELECT role FROM profiles WHERE user_id = :uid"), {"uid": member}
        ).scalar_one()
        assert after == role.value

    def test_the_lead_can_add_a_person_to_their_own_chapter(self, db: Connection) -> None:
        lead = make_profile(db, Role.LEAD)
        with acting_as(db, lead) as connection:
            connection.execute(
                sa.text("""
                    INSERT INTO profiles (user_id, chapter_id, display_name, email, role)
                    VALUES (:uid, :cid, 'New Volunteer', 'newvol@test.invalid', 'volunteer')
                    """),
                {"uid": uuid.uuid4(), "cid": CHAPTER_ID},
            )

    @pytest.mark.parametrize("role", ALL_ROLES)
    def test_nobody_can_delete_a_person(self, db: Connection, role: Role) -> None:
        """Removing a user reassigns their items instead, so DELETE stays denied."""
        member = make_profile(db, role)
        victim = make_profile(db, Role.VOLUNTEER, name="Victim")
        with acting_as(db, member) as connection, pytest.raises(sa.exc.ProgrammingError):
            connection.execute(
                sa.text("DELETE FROM profiles WHERE user_id = :uid"), {"uid": victim}
            )


class TestChapterWrites:
    @pytest.mark.parametrize("role", [Role.CORE, Role.VOLUNTEER])
    def test_a_non_lead_cannot_change_the_chapter_timezone(
        self, db: Connection, role: Role
    ) -> None:
        """The timezone is load-bearing for every stored date."""
        member = make_profile(db, role)
        with acting_as(db, member) as connection:
            connection.execute(sa.text("UPDATE chapters SET timezone = 'UTC'"))
        after = db.execute(
            sa.text("SELECT timezone FROM chapters WHERE id = :cid"), {"cid": CHAPTER_ID}
        ).scalar_one()
        assert after == "Asia/Kolkata"

    def test_the_lead_can_change_their_own_chapter(self, db: Connection) -> None:
        lead = make_profile(db, Role.LEAD)
        with acting_as(db, lead) as connection:
            connection.execute(sa.text("UPDATE chapters SET name = 'Renamed'"))
            visible = connection.execute(sa.text("SELECT name FROM chapters")).scalar_one()
            assert visible == "Renamed"


class TestSoftDeletedMembers:
    def test_a_soft_deleted_member_has_no_chapter_and_sees_nothing(self, db: Connection) -> None:
        member = make_profile(db, Role.CORE)
        db.execute(
            sa.text("UPDATE profiles SET deleted_at = now() WHERE user_id = :uid"),
            {"uid": member},
        )
        with acting_as(db, member) as connection:
            assert _count(connection, "chapters") == 0
            assert _count(connection, "profiles") == 0

    def test_a_soft_deleted_member_is_invisible_to_others(self, db: Connection) -> None:
        gone = make_profile(db, Role.VOLUNTEER, name="Departed")
        db.execute(
            sa.text("UPDATE profiles SET deleted_at = now() WHERE user_id = :uid"),
            {"uid": gone},
        )
        lead = make_profile(db, Role.LEAD)
        with acting_as(db, lead) as connection:
            visible = connection.execute(sa.text("SELECT user_id FROM profiles")).scalars().all()
            assert gone not in visible
