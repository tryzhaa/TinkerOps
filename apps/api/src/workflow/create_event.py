"""Create an event from a validated brief: the one place events are inserted.

Both the plain form and the command box end here, so an event made either way
gets the same root trace id, the same first history row and the same checklist.
"""

import uuid

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from observability.tracing import get_tracer
from routes.event_form import Brief
from workflow.checklist import seed_checklist


def insert_event(
    connection: Connection,
    chapter_id: uuid.UUID,
    brief: Brief,
    *,
    source: str = "form",
    is_dry_run: bool = False,
) -> uuid.UUID:
    connection.execute(sa.text("SELECT set_config('app.brief_source', :s, true)"), {"s": source})
    event_id = uuid.uuid4()
    # One root trace for the event's whole life, created here and never replaced.
    trace_id = get_tracer().start_event_run(str(event_id))
    connection.execute(
        sa.text("""
            INSERT INTO events (id, chapter_id, title, event_type, description, starts_at, ends_at,
                                mode, venue_text, online_link, mentor_text,
                                target_departments, target_years, budget_amount, trace_id,
                                is_dry_run)
            VALUES (:id, :chapter, :title, CAST(:event_type AS event_type), :description,
                    :starts_at, :ends_at, CAST(:mode AS event_mode), :venue, :link,
                    :mentor, :departments, :years, :budget, :trace, :dry)
            """),
        {
            "id": event_id,
            "chapter": chapter_id,
            "title": brief.title,
            "event_type": brief.event_type,
            "description": brief.description,
            "starts_at": brief.starts_at,
            "ends_at": brief.ends_at,
            "mode": brief.mode,
            "venue": brief.venue_text,
            "link": brief.online_link,
            "mentor": brief.mentor_text,
            "departments": brief.target_departments,
            "years": brief.target_years,
            "budget": brief.budget_amount,
            # The root trace for this event's whole run (docs/agents.md, Tracing).
            "trace": trace_id,
            "dry": is_dry_run,
        },
    )
    seed_checklist(connection, chapter_id, event_id)
    return event_id
