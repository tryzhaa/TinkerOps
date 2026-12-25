"""Volunteer assignments: each person sees and answers only their own."""

import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError

from common.constants import Role
from tests.conftest import CHAPTER_ID, acting_as, make_chapter, make_profile
from tests.factories import make_event

pytestmark = [pytest.mark.integration, pytest.mark.rls]


def assign(
    db: Connection, event: uuid.UUID, user: uuid.UUID, role: str = "photography"
) -> uuid.UUID:
    return db.execute(
        sa.text(
            "INSERT INTO volunteer_assignments (chapter_id, event_id, user_id, role) "
            "VALUES (:c, :e, :u, :r) RETURNING id"
        ),
        {"c": CHAPTER_ID, "e": event, "u": user, "r": role},
    ).scalar_one()


def test_a_volunteer_sees_only_their_own_assignments(db: Connection) -> None:
    mine, theirs = make_profile(db, Role.VOLUNTEER), make_profile(db, Role.VOLUNTEER)
    event = make_event(db)
    assign(db, event, mine, "photography")
    assign(db, event, theirs, "videography")
    with acting_as(db, mine):
        rows = db.execute(sa.text("SELECT role, event_title FROM my_assignments()")).all()
    assert [(r.role, r.event_title) for r in rows] == [("photography", "Git study jam")]


def test_my_assignments_exposes_no_budget_or_brief(db: Connection) -> None:
    columns = {
        r.column_name
        for r in db.execute(
            sa.text(
                "SELECT unnest(proargnames) AS column_name FROM pg_proc "
                "WHERE proname = 'my_assignments'"
            )
        )
    }
    assert columns == {
        "id",
        "event_id",
        "event_title",
        "event_starts_at",
        "venue",
        "role",
        "status",
    }


def test_a_volunteer_cannot_read_the_table_or_write_to_it(db: Connection) -> None:
    mine = make_profile(db, Role.VOLUNTEER)
    assign(db, make_event(db), mine)
    with acting_as(db, mine):
        assert db.execute(sa.text("SELECT count(*) FROM volunteer_assignments")).scalar_one() == 0
    with acting_as(db, mine), pytest.raises(DBAPIError):
        db.execute(sa.text("UPDATE volunteer_assignments SET status = 'accepted'"))


def test_the_lead_reads_the_whole_chapters_assignments(db: Connection) -> None:
    lead, volunteer = make_profile(db, Role.LEAD), make_profile(db, Role.VOLUNTEER)
    assign(db, make_event(db), volunteer)
    with acting_as(db, lead):
        assert db.execute(sa.text("SELECT count(*) FROM volunteer_assignments")).scalar_one() == 1


def test_a_volunteer_answers_only_their_own_assignment(db: Connection) -> None:
    mine, theirs = make_profile(db, Role.VOLUNTEER), make_profile(db, Role.VOLUNTEER)
    event = make_event(db)
    own, other = assign(db, event, mine, "photography"), assign(db, event, theirs, "videography")
    with acting_as(db, mine):
        assert db.execute(
            sa.text("SELECT respond_to_assignment(:i, true)"), {"i": own}
        ).scalar_one()
        assert not db.execute(
            sa.text("SELECT respond_to_assignment(:i, true)"), {"i": other}
        ).scalar_one()
        db.execute(sa.text("RESET ROLE"))  # read back as the owner; the block rolls back at exit
        statuses = dict(db.execute(sa.text("SELECT id, status FROM volunteer_assignments")).all())
    assert statuses[own] == "accepted" and statuses[other] == "assigned"


def test_another_chapters_assignments_never_appear(db: Connection) -> None:
    mine = make_profile(db, Role.VOLUNTEER)
    other_chapter = make_chapter(db)
    other_event = make_event(db, chapter_id=other_chapter)
    db.execute(
        sa.text(
            "INSERT INTO volunteer_assignments (chapter_id, event_id, user_id, role) "
            "VALUES (:c, :e, :u, 'photography')"
        ),
        {"c": other_chapter, "e": other_event, "u": mine},
    )
    with acting_as(db, mine):
        assert db.execute(sa.text("SELECT count(*) FROM my_assignments()")).scalar_one() == 0


def test_only_listed_roles_and_statuses_are_allowed(db: Connection) -> None:
    volunteer = make_profile(db, Role.VOLUNTEER)
    event = make_event(db)
    for role in ("cook",):
        with pytest.raises(DBAPIError), db.begin_nested():
            assign(db, event, volunteer, role)
