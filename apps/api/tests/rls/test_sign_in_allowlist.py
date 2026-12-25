"""Sign-in goes through the allowlist and nothing else (docs/roles-permissions.md)."""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError

from common.constants import Role
from tests.conftest import CHAPTER_ID, acting_as, make_profile

pytestmark = [pytest.mark.integration, pytest.mark.rls]


def _allow(db: Connection, email: str, role: Role = Role.VOLUNTEER) -> None:
    db.execute(
        sa.text("INSERT INTO allowlist (chapter_id, email, role) VALUES (:c, :e, :r)"),
        {"c": CHAPTER_ID, "e": email, "r": role.value},
    )


@contextmanager
def signed_in_as(db: Connection, user_id: uuid.UUID, email: str) -> Iterator[Connection]:
    """Run as `authenticated` with both the subject and email claims set."""
    with acting_as(db, user_id) as connection:
        connection.execute(
            sa.text("SELECT set_config('request.jwt.claim.email', :e, true)"), {"e": email}
        )
        yield connection


def _sign_in(connection: Connection) -> tuple[str, str]:
    row = connection.execute(sa.text("SELECT role::text, email FROM sign_in_profile()")).one()
    return row.role, row.email


def test_an_allowlisted_user_gets_the_role_the_lead_chose(db: Connection) -> None:
    _allow(db, "asha@test.invalid", Role.CORE)
    with signed_in_as(db, uuid.uuid4(), "asha@test.invalid") as connection:
        assert _sign_in(connection) == ("core", "asha@test.invalid")


def test_matching_ignores_capitalisation_and_stray_spaces(db: Connection) -> None:
    _allow(db, "asha@test.invalid", Role.VOLUNTEER)
    with signed_in_as(db, uuid.uuid4(), "  Asha@Test.Invalid ") as connection:
        assert _sign_in(connection)[0] == "volunteer"


def test_someone_not_on_the_allowlist_is_refused_and_gets_no_profile(db: Connection) -> None:
    stranger = uuid.uuid4()
    with (
        signed_in_as(db, stranger, "stranger@test.invalid") as connection,
        pytest.raises(DBAPIError, match="allowlist"),
    ):
        _sign_in(connection)
    count = db.execute(
        sa.text("SELECT count(*) FROM profiles WHERE user_id = :u"), {"u": stranger}
    ).scalar_one()
    assert count == 0


def test_a_user_cannot_sign_in_with_someone_elses_address(db: Connection) -> None:
    """The email is read from the signed claim; there is no argument to spoof."""
    _allow(db, "lead@test.invalid", Role.LEAD)
    with (
        signed_in_as(db, uuid.uuid4(), "attacker@test.invalid") as connection,
        pytest.raises(DBAPIError),
    ):
        _sign_in(connection)


def test_signing_in_twice_returns_the_same_profile(db: Connection) -> None:
    _allow(db, "asha@test.invalid", Role.CORE)
    # One block: acting_as rolls back on exit, so both calls must share it.
    with signed_in_as(db, uuid.uuid4(), "asha@test.invalid") as connection:
        first = _sign_in(connection)
        second = _sign_in(connection)
        count = connection.execute(
            sa.text("SELECT count(*) FROM profiles WHERE user_id = auth.uid()")
        ).scalar_one()
    assert first == second == ("core", "asha@test.invalid")
    assert count == 1


def test_no_one_can_choose_their_own_role_by_inserting_a_profile(db: Connection) -> None:
    with (
        acting_as(db, uuid.uuid4()) as connection,
        pytest.raises(DBAPIError),
    ):
        connection.execute(
            sa.text(
                "INSERT INTO profiles (user_id, chapter_id, display_name, email, role) "
                "VALUES (:u, :c, 'x', 'x@test.invalid', 'lead')"
            ),
            {"u": uuid.uuid4(), "c": CHAPTER_ID},
        )


def test_an_unauthenticated_session_cannot_sign_in(db: Connection) -> None:
    with pytest.raises(DBAPIError, match="not signed in"), db.begin_nested():
        db.execute(sa.text("SELECT * FROM sign_in_profile()"))


@pytest.mark.parametrize("role", [Role.CORE, Role.VOLUNTEER])
def test_only_the_lead_can_read_or_edit_the_allowlist(db: Connection, role: Role) -> None:
    _allow(db, "someone@test.invalid")
    member = make_profile(db, role)
    with acting_as(db, member) as connection:
        assert connection.execute(sa.text("SELECT count(*) FROM allowlist")).scalar_one() == 0
    with acting_as(db, member) as connection, pytest.raises(DBAPIError):
        connection.execute(
            sa.text(
                "INSERT INTO allowlist (chapter_id, email, role) "
                "VALUES (:c, 'me@test.invalid', 'lead')"
            ),
            {"c": CHAPTER_ID},
        )


def test_the_lead_manages_the_allowlist(db: Connection) -> None:
    lead = make_profile(db, Role.LEAD)
    with acting_as(db, lead) as connection:
        connection.execute(
            sa.text(
                "INSERT INTO allowlist (chapter_id, email, role) "
                "VALUES (:c, 'new@test.invalid', 'core')"
            ),
            {"c": CHAPTER_ID},
        )
        assert connection.execute(sa.text("SELECT count(*) FROM allowlist")).scalar_one() == 1
        connection.execute(sa.text("DELETE FROM allowlist WHERE email = 'new@test.invalid'"))
        assert connection.execute(sa.text("SELECT count(*) FROM allowlist")).scalar_one() == 0


def test_an_unnormalised_email_cannot_be_stored(db: Connection) -> None:
    with pytest.raises(DBAPIError, match="allowlist_email_check"):
        _allow(db, "Mixed@Case.invalid")
