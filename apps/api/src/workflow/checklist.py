"""Seeding and rescheduling an event's checklist (docs/data-model.md).

Items come from the chapter's template: a template for the event's type if there is
one, otherwise the default. Due dates are counted in local days before the event,
in the chapter's time zone, never as UTC arithmetic.
"""

import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from common.dates import days_before


def _timezone(connection: Connection, chapter_id: uuid.UUID) -> str:
    return connection.execute(
        sa.text("SELECT timezone FROM chapters WHERE id = :c"), {"c": chapter_id}
    ).scalar_one()


def seed_checklist(connection: Connection, chapter_id: uuid.UUID, event_id: uuid.UUID) -> int:
    """Create the event's items from the template. Idempotent: returns how many were added."""
    if connection.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM checklist_items WHERE event_id = :e)"),
        {"e": event_id},
    ).scalar_one():
        return 0
    event = connection.execute(
        sa.text("SELECT starts_at, event_type::text AS event_type FROM events WHERE id = :e"),
        {"e": event_id},
    ).one()
    template = connection.execute(
        sa.text(
            "SELECT id FROM checklist_templates WHERE chapter_id = :c "
            "AND (event_type = CAST(:t AS event_type) OR event_type IS NULL) "
            "ORDER BY event_type IS NULL, created_at LIMIT 1"
        ),
        {"c": chapter_id, "t": event.event_type},
    ).scalar_one_or_none()
    if template is None:
        return 0
    timezone = _timezone(connection, chapter_id)
    items = connection.execute(
        sa.text(
            "SELECT label, default_offset_days FROM checklist_template_items "
            "WHERE template_id = :t ORDER BY position"
        ),
        {"t": template},
    ).all()
    for item in items:
        connection.execute(
            sa.text(
                "INSERT INTO checklist_items (chapter_id, event_id, label, due_at, offset_days) "
                "VALUES (:c, :e, :l, :due, :o)"
            ),
            {
                "c": chapter_id,
                "e": event_id,
                "l": item.label,
                "due": days_before(event.starts_at, item.default_offset_days, timezone),
                "o": item.default_offset_days,
            },
        )
    return len(items)


def reschedule(
    connection: Connection, chapter_id: uuid.UUID, event_id: uuid.UUID, starts_at: datetime
) -> int:
    """Move due dates with the event. Done items and hand-set dates are left alone."""
    timezone = _timezone(connection, chapter_id)
    rows = connection.execute(
        sa.text(
            "SELECT id, offset_days FROM checklist_items WHERE event_id = :e AND chapter_id = :c "
            "AND NOT done AND offset_days IS NOT NULL"
        ),
        {"e": event_id, "c": chapter_id},
    ).all()
    for row in rows:
        connection.execute(
            sa.text("UPDATE checklist_items SET due_at = :d, updated_at = now() WHERE id = :i"),
            {"d": days_before(starts_at, row.offset_days, timezone), "i": row.id},
        )
    return len(rows)
