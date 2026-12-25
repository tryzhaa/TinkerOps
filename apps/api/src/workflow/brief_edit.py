"""Editing a brief that may already have approved work built on it.

Runs as the service (the state machine is the only writer of task status and of
approval voiding), so every query is scoped to the caller's chapter and the route
checks the caller is the lead before it gets here (docs/roles-permissions.md).
"""

import json
import uuid
from dataclasses import asdict, dataclass
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from common.constants import ArtifactKind, EventMode, EventType
from routes.event_form import Brief
from workflow import spans
from workflow.checklist import reschedule
from workflow.enums import TaskStatus
from workflow.plans import store_default_plan
from workflow.staleness import ArtifactRow, Impact, TaskRow, compute_impact
from workflow.transitions import require_transition

BRIEF_FIELDS = (
    "title", "event_type", "mode", "starts_at", "ends_at", "venue_text", "online_link",
    "mentor_text", "target_departments", "target_years", "budget_amount", "description",
)  # fmt: skip

LABELS = {
    "title": "the title", "event_type": "the event type", "mode": "offline/online",
    "starts_at": "the start time", "ends_at": "the end time", "venue_text": "the venue",
    "online_link": "the meeting link", "mentor_text": "the mentor",
    "target_departments": "the target departments", "target_years": "the target years",
    "budget_amount": "the budget", "description": "the description",
}  # fmt: skip


class VersionConflictError(Exception):
    """Someone else changed the brief since this edit started."""


@dataclass(frozen=True)
class Applied:
    brief_version: int
    changed: tuple[str, ...]
    impact: Impact


def current_brief(connection: Connection, event_id: uuid.UUID, chapter_id: uuid.UUID) -> dict:
    row = (
        connection.execute(
            sa.text(
                "SELECT title, event_type::text AS event_type, mode::text AS mode, starts_at, "
                "ends_at, venue_text, online_link, mentor_text, target_departments, "
                "target_years, budget_amount, description, brief_version "
                "FROM events WHERE id = :e AND chapter_id = :c"
            ),
            {"e": event_id, "c": chapter_id},
        )
        .mappings()
        .one_or_none()
    )
    return dict(row) if row else {}


def changed_fields(current: dict[str, Any], brief: Brief) -> list[str]:
    new = asdict(brief)
    return [f for f in BRIEF_FIELDS if current.get(f) != new.get(f)]


def _state(
    connection: Connection, event_id: uuid.UUID, chapter_id: uuid.UUID
) -> tuple[list[ArtifactRow], list[TaskRow]]:
    artifacts = [
        ArtifactRow(
            id=r.id,
            kind=ArtifactKind(r.kind),
            brief_version=r.brief_version,
            stale=r.stale,
            approved=r.approved,
            published=r.published_at is not None,
        )
        for r in connection.execute(
            sa.text(
                "SELECT a.id, a.kind::text AS kind, a.brief_version, a.stale, a.published_at, "
                "EXISTS (SELECT 1 FROM approvals p WHERE p.artifact_id = a.id "
                "AND p.status = 'approved') AS approved "
                "FROM artifacts a WHERE a.event_id = :e AND a.chapter_id = :c"
            ),
            {"e": event_id, "c": chapter_id},
        )
    ]
    tasks = [
        TaskRow(r.id, r.name, TaskStatus(r.status), r.artifact_id, tuple(r.depends_on))
        for r in connection.execute(
            sa.text(
                "SELECT id, name, status::text AS status, artifact_id, depends_on "
                "FROM tasks WHERE event_id = :e AND chapter_id = :c"
            ),
            {"e": event_id, "c": chapter_id},
        )
    ]
    return artifacts, tasks


def preview(
    connection: Connection, event_id: uuid.UUID, chapter_id: uuid.UUID, changed: list[str]
) -> Impact:
    """What saving would undo. A pure read: nothing is written."""
    current = current_brief(connection, event_id, chapter_id)
    artifacts, tasks = _state(connection, event_id, chapter_id)
    return compute_impact(changed, current["brief_version"] + 1, artifacts, tasks)


def apply_edit(
    connection: Connection,
    event_id: uuid.UUID,
    chapter_id: uuid.UUID,
    actor_id: uuid.UUID,
    brief: Brief,
    expected_version: int,
) -> Applied:
    """Save the brief, then stale, void and reopen, in the caller's transaction."""
    locked = connection.execute(
        sa.text("SELECT brief_version FROM events WHERE id = :e AND chapter_id = :c FOR UPDATE"),
        {"e": event_id, "c": chapter_id},
    ).scalar_one()
    if locked != expected_version:
        raise VersionConflictError
    current = current_brief(connection, event_id, chapter_id)
    changed = changed_fields(current, brief)
    if not changed:
        return Applied(locked, (), Impact())

    artifacts, tasks = _state(connection, event_id, chapter_id)
    new_version = locked + 1
    impact = compute_impact(changed, new_version, artifacts, tasks)

    new = asdict(brief)
    connection.execute(
        sa.text(
            "UPDATE events SET title=:title, event_type=CAST(:event_type AS event_type), "
            "mode=CAST(:mode AS event_mode), starts_at=:starts_at, ends_at=:ends_at, "
            "venue_text=:venue_text, online_link=:online_link, mentor_text=:mentor_text, "
            "target_departments=:target_departments, target_years=:target_years, "
            "budget_amount=:budget_amount, description=:description, updated_at=now() "
            "WHERE id=:e AND chapter_id=:c"
        ),
        {**new, "e": event_id, "c": chapter_id},
    )
    # The database trigger, not this code, increments the version; check it did.
    assert (
        connection.execute(
            sa.text("SELECT brief_version FROM events WHERE id = :e"), {"e": event_id}
        ).scalar_one()
        == new_version
    )

    spans.between_tasks(
        connection,
        event_id,
        "brief_version",
        version=new_version,
        fields=sorted(changed),
        stale_artifacts=len(impact.artifact_ids),
        reopened_tasks=len(impact.reopened_ids),
    )
    if impact.artifact_ids:
        ids = list(impact.artifact_ids)
        connection.execute(
            sa.text("UPDATE artifacts SET stale = true, updated_at = now() WHERE id = ANY(:ids)"),
            {"ids": ids},
        )
        connection.execute(
            sa.text(
                "UPDATE approvals SET status = 'voided', updated_at = now(), "
                "note = coalesce(note || ' | ', '') || :why "
                "WHERE artifact_id = ANY(:ids) AND status = 'approved'"
            ),
            {"ids": ids, "why": f"voided by brief change to v{new_version}"},
        )
    if any(a.kind is ArtifactKind.PLAN and a.id in impact.artifact_ids for a in artifacts):
        # The task set itself may be wrong now (e.g. offline became online), so the lead
        # is given a fresh plan to approve; nothing new is released until they do.
        store_default_plan(
            connection, chapter_id, event_id, EventMode(brief.mode), EventType(brief.event_type),
            "the event's mode or type changed",
        )  # fmt: skip
    for task in tasks:
        if task.id in impact.reopened_ids:
            require_transition(task.status, TaskStatus.PENDING)
            connection.execute(
                sa.text(
                    "UPDATE tasks SET status = 'pending', attempts = 0, last_error = NULL, "
                    "next_run_at = NULL, updated_at = now() WHERE id = :t"
                ),
                {"t": task.id},
            )

    if "starts_at" in changed:
        reschedule(connection, chapter_id, event_id, new["starts_at"])

    diff = {f: {"from": _plain(current.get(f)), "to": _plain(new[f])} for f in changed}
    connection.execute(
        sa.text(
            "INSERT INTO event_brief_history (chapter_id, event_id, version, changes, source) "
            "VALUES (:c, :e, :v, CAST(:changes AS jsonb), 'edit')"
        ),
        {"c": chapter_id, "e": event_id, "v": new_version, "changes": json.dumps(diff)},
    )
    connection.execute(
        sa.text(
            "INSERT INTO audit_log (chapter_id, actor_id, action, entity, entity_id, details) "
            "VALUES (:c, :a, 'brief.edit', 'event', :e, CAST(:d AS jsonb))"
        ),
        {
            "c": chapter_id,
            "a": actor_id,
            "e": event_id,
            # Field names and counts only: never the values, which may name people.
            "d": json.dumps(
                {
                    "version": new_version,
                    "fields": changed,
                    "artifacts_stale": len(impact.artifact_ids),
                    "approvals_voided": len(impact.voided),
                    "tasks_reopened": len(impact.reopened_ids),
                }
            ),
        },
    )
    return Applied(new_version, tuple(changed), impact)


def _plain(value: Any) -> Any:
    if isinstance(value, list):
        return value
    return value if isinstance(value, str | int | float | type(None)) else str(value)
