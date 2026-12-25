"""Recording what happens as spans under the event's one root trace (docs/agents.md, Tracing).

Everything here passes through the redaction scrubber in the tracer, and records roles,
outcomes and durations only: never an email, a user id, an OTP or free text from a brief.
"""

import uuid

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from observability.tracing import get_tracer


def trace_of(connection: Connection, event_id: uuid.UUID) -> str | None:
    return connection.execute(
        sa.text("SELECT trace_id FROM events WHERE id = :e"), {"e": event_id}
    ).scalar_one_or_none()


def approval_decided(connection: Connection, approval_id: uuid.UUID, outcome: str) -> None:
    """One `approval` span: the outcome, the approver's role and how long it waited."""
    row = connection.execute(
        sa.text(
            "SELECT e.trace_id, a.kind::text AS kind, "
            "extract(epoch FROM (now() - p.created_at)) AS waited "
            "FROM approvals p JOIN artifacts a ON a.id = p.artifact_id "
            "JOIN events e ON e.id = a.event_id WHERE p.id = :p"
        ),
        {"p": approval_id},
    ).one_or_none()
    if row is None:
        return
    # Only the lead decides approvals, so the role is a constant, not read from a profile.
    with get_tracer().task_span(
        row.trace_id,
        "approval",
        "approval",
        outcome=outcome,
        role="lead",
        artifact_kind=row.kind,
        waited_seconds=round(float(row.waited or 0)),
    ):
        pass


def between_tasks(
    connection: Connection, event_id: uuid.UUID, name: str, **metadata: object
) -> None:
    """A span event for something that happens between tasks, e.g. a brief change."""
    trace_id = trace_of(connection, event_id)
    if trace_id:
        get_tracer().record(trace_id, name, **metadata)


def helper_event(payload: dict[str, object], name: str, **metadata: object) -> None:
    """A helper-job span event, nested under the root trace the job payload carries."""
    trace_id = payload.get("trace_id")
    if isinstance(trace_id, str):
        get_tracer().record(trace_id, name, **metadata)
