"""What a volunteer can see and do with the checklist, enforced by the database."""

import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError

from common.constants import Role
from tests.conftest import CHAPTER_ID, acting_as, make_chapter, make_profile
from tests.factories import make_event

pytestmark = [pytest.mark.integration, pytest.mark.rls]


def item(db: Connection, event: uuid.UUID, owner: uuid.UUID | None, label: str = "Venue booked"):
    return db.execute(
        sa.text(
            "INSERT INTO checklist_items (chapter_id, event_id, label, owner_id, offset_days) "
            "VALUES (:c, :e, :l, :o, 3) RETURNING id"
        ),
        {"c": CHAPTER_ID, "e": event, "l": label, "o": owner},
    ).scalar_one()


def test_a_volunteer_sees_only_their_own_items_with_the_event_title(db: Connection) -> None:
    mine, theirs = make_profile(db, Role.VOLUNTEER), make_profile(db, Role.VOLUNTEER)
    event = make_event(db)
    item(db, event, mine, "Mine")
    item(db, event, theirs, "Theirs")
    with acting_as(db, mine):
        rows = db.execute(sa.text("SELECT label, event_title FROM my_checklist()")).all()
    assert [(r.label, r.event_title) for r in rows] == [("Mine", "Git study jam")]


def test_my_checklist_exposes_no_budget_brief_or_other_event_columns(db: Connection) -> None:
    columns = {
        r.column_name
        for r in db.execute(
            sa.text(
                "SELECT unnest(proargnames) AS column_name FROM pg_proc "
                "WHERE proname = 'my_checklist'"
            )
        )
    }
    assert columns == {
        "id", "event_id", "event_title", "event_starts_at", "label", "due_at", "done", "note"
    }  # fmt: skip


def test_a_volunteer_still_cannot_read_the_event_itself(db: Connection) -> None:
    volunteer = make_profile(db, Role.VOLUNTEER)
    item(db, make_event(db), volunteer)
    with acting_as(db, volunteer):
        assert db.execute(sa.text("SELECT count(*) FROM events")).scalar_one() == 0


def test_another_chapters_items_never_appear(db: Connection) -> None:
    mine = make_profile(db, Role.VOLUNTEER)
    other = make_chapter(db)
    event = make_event(db, chapter_id=other)
    db.execute(
        sa.text(
            "INSERT INTO checklist_items (chapter_id, event_id, label, owner_id) "
            "VALUES (:c, :e, 'x', :o)"
        ),
        {"c": other, "e": event, "o": mine},
    )
    with acting_as(db, mine):
        assert db.execute(sa.text("SELECT count(*) FROM my_checklist()")).scalar_one() == 0


def test_a_volunteer_cannot_move_an_items_date_or_offset(db: Connection) -> None:
    volunteer = make_profile(db, Role.VOLUNTEER)
    mine = item(db, make_event(db), volunteer)
    for change in ("offset_days = 9", "due_at = now()"):
        with acting_as(db, volunteer), pytest.raises(DBAPIError, match="only the lead"):
            db.execute(sa.text(f"UPDATE checklist_items SET {change} WHERE id = :i"), {"i": mine})


def test_every_edit_is_attributed_without_recording_the_note_text(db: Connection) -> None:
    volunteer = make_profile(db, Role.VOLUNTEER)
    mine = item(db, make_event(db), volunteer)
    with acting_as(db, volunteer):
        db.execute(
            sa.text(
                "UPDATE checklist_items SET done = true, done_at = now(), "
                "note = 'asked Meera, 98765' WHERE id = :i"
            ),
            {"i": mine},
        )
        db.execute(sa.text("RESET ROLE"))  # the audit log is lead-only; read it as the owner
        row = db.execute(
            sa.text(
                "SELECT actor_id, details FROM audit_log "
                "WHERE entity_id = :i AND action = 'checklist.edit'"
            ),
            {"i": mine},
        ).one()
    assert row.actor_id == volunteer
    assert sorted(row.details["fields"]) == ["done", "note"]
    assert "Meera" not in str(row.details) and "98765" not in str(row.details)
