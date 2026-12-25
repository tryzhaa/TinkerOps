"""Seeding and rescheduling the checklist."""

from datetime import UTC, datetime

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Connection

from tests.conftest import CHAPTER_ID
from tests.factories import make_event
from workflow.checklist import reschedule, seed_checklist

pytestmark = pytest.mark.integration


def items(db: Connection, event):
    return db.execute(
        sa.text(
            "SELECT label, due_at, offset_days, done FROM checklist_items "
            "WHERE event_id = :e ORDER BY offset_days DESC, label"
        ),
        {"e": event},
    ).all()


def test_the_default_ten_items_are_created_with_due_dates_in_local_days(db: Connection) -> None:
    event = make_event(db)
    assert seed_checklist(db, CHAPTER_ID, event) == 10
    start = db.execute(
        sa.text("SELECT starts_at FROM events WHERE id = :e"), {"e": event}
    ).scalar_one()
    rows = items(db, event)
    assert len(rows) == 10
    for row in rows:
        local_start = start.astimezone(rows[0].due_at.tzinfo)
        gap = (local_start.date() - row.due_at.astimezone(local_start.tzinfo).date()).days
        assert gap == row.offset_days
        assert row.due_at.astimezone(local_start.tzinfo).time() == local_start.time()


def test_seeding_twice_adds_nothing(db: Connection) -> None:
    event = make_event(db)
    seed_checklist(db, CHAPTER_ID, event)
    assert seed_checklist(db, CHAPTER_ID, event) == 0
    assert len(items(db, event)) == 10


def test_a_template_for_the_events_type_beats_the_default(db: Connection) -> None:
    template = db.execute(
        sa.text(
            "INSERT INTO checklist_templates (chapter_id, name, event_type) "
            "VALUES (:c, 'Study jam', 'study_jam') RETURNING id"
        ),
        {"c": CHAPTER_ID},
    ).scalar_one()
    db.execute(
        sa.text(
            "INSERT INTO checklist_template_items (chapter_id, template_id, label, "
            "default_offset_days, position) VALUES (:c, :t, 'Only item', 2, 1)"
        ),
        {"c": CHAPTER_ID, "t": template},
    )
    event = make_event(db)
    assert seed_checklist(db, CHAPTER_ID, event) == 1
    assert items(db, event)[0].label == "Only item"


def test_moving_the_event_moves_open_items_but_not_done_or_hand_set_ones(db: Connection) -> None:
    event = make_event(db)
    seed_checklist(db, CHAPTER_ID, event)
    db.execute(
        sa.text(
            "UPDATE checklist_items SET done = true, done_at = now() "
            "WHERE event_id = :e AND label = 'Venue booked and set up'"
        ),
        {"e": event},
    )
    db.execute(
        sa.text(
            "UPDATE checklist_items SET offset_days = NULL WHERE event_id = :e "
            "AND label = 'Attendance method ready'"
        ),
        {"e": event},
    )
    before = {r.label: r.due_at for r in items(db, event)}
    moved = datetime(2099, 6, 1, 9, 30, tzinfo=UTC)
    changed = reschedule(db, CHAPTER_ID, event, moved)
    after = {r.label: r.due_at for r in items(db, event)}
    assert changed == 8
    assert after["Venue booked and set up"] == before["Venue booked and set up"]
    assert after["Attendance method ready"] == before["Attendance method ready"]
    assert after["Mentor confirmed and briefed"] > before["Mentor confirmed and briefed"]
