"""Plans as artifacts, and tasks made from an approved plan (docs/workflow-engine.md, Planning).

A plan is stored as an artifact of kind `plan` and passes the ordinary approval
gate. Until it is approved no task row exists, so nothing can run. Approving it
creates the tasks, and the engine releases the first ones.

The plan is validated again at approval: what was stored is untrusted until the
moment it is acted on.
"""

import uuid
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from agents.planner import PlanOutcome
from common.constants import ArtifactKind, EventMode, EventType
from common.dates import days_before
from workflow.approvals import create_version
from workflow.plan import PlannedTask, PlanValidationError, default_plan, validate_proposed_plan
from workflow.task_catalogue import TaskType, spec


def label(task_type: TaskType | str) -> str:
    return str(getattr(task_type, "value", task_type)).replace("_", " ").capitalize()


def plan_content(tasks: Sequence[PlannedTask], source: str, reason: str | None) -> dict[str, Any]:
    return {
        "source": source,
        "reason": reason,
        "tasks": [
            {
                "task_type": t.task_type.value,
                "depends_on": sorted(d.value for d in t.depends_on),
                "due_offset_days": t.due_offset_days,
            }
            for t in tasks
        ],
    }


def store_outcome(
    connection: Connection, chapter_id: uuid.UUID, event_id: uuid.UUID, outcome: PlanOutcome
) -> tuple[uuid.UUID, uuid.UUID]:
    """Store a planner outcome as a pending plan artifact."""
    return create_version(
        connection,
        chapter_id,
        event_id,
        ArtifactKind.PLAN,
        plan_content(outcome.tasks, outcome.source, outcome.reason),
        created_by="agent",
        source=outcome.source,
        prompt_version=(
            f"{outcome.prompt.id}@{outcome.prompt.version}" if outcome.source == "agent" else None
        ),
    )


def store_default_plan(
    connection: Connection,
    chapter_id: uuid.UUID,
    event_id: uuid.UUID,
    mode: EventMode,
    event_type: EventType,
    reason: str,
) -> tuple[uuid.UUID, uuid.UUID]:
    """A rule-made plan, for when nothing needs the planner (e.g. the event's mode changed)."""
    return create_version(
        connection,
        chapter_id,
        event_id,
        ArtifactKind.PLAN,
        plan_content(default_plan(mode, event_type), "rule", reason),
        created_by="agent",
        source="rule",
    )


def has_live_plan(connection: Connection, event_id: uuid.UUID) -> bool:
    """A plan that is pending or approved and still current."""
    return bool(
        connection.execute(
            sa.text(
                "SELECT EXISTS (SELECT 1 FROM artifacts a JOIN events e ON e.id = a.event_id "
                "JOIN approvals p ON p.artifact_id = a.id "
                "WHERE a.event_id = :e AND a.kind = 'plan' "
                "AND NOT a.stale AND a.brief_version = e.brief_version "
                "AND p.status IN ('pending', 'approved'))"
            ),
            {"e": event_id},
        ).scalar_one()
    )


def validated(content: dict[str, Any], mode: str) -> tuple[PlannedTask, ...]:
    """The stored plan, checked again. Raises PlanValidationError."""
    return validate_proposed_plan(content.get("tasks", []), EventMode(mode))


def check_before_approval(
    connection: Connection, event_id: uuid.UUID, content: dict[str, Any]
) -> None:
    mode = connection.execute(
        sa.text("SELECT mode::text FROM events WHERE id = :e"), {"e": event_id}
    ).scalar_one()
    validated(content, mode)


def instantiate(
    connection: Connection,
    chapter_id: uuid.UUID,
    event_id: uuid.UUID,
    plan_artifact_id: uuid.UUID,
    content: dict[str, Any],
) -> int:
    """Create (or update) the tasks an approved plan asks for. Returns how many it names.

    A second plan for the same event (after a mode change) reuses rows by task
    type, because one task per type per event is a database rule; tasks the new
    plan no longer names are skipped if they have not started.
    """
    event = connection.execute(
        sa.text(
            "SELECT mode::text AS mode, starts_at, "
            "(SELECT timezone FROM chapters WHERE id = :c) AS tz FROM events WHERE id = :e"
        ),
        {"e": event_id, "c": chapter_id},
    ).one()
    try:
        planned = validated(content, event.mode)
    except PlanValidationError as exc:  # approval checks first; this is the backstop
        raise ValueError(f"plan is not valid: {exc}") from exc
    by_type = {t.task_type: t for t in planned}
    names = [t.value for t in by_type]

    connection.execute(
        sa.text(
            "UPDATE tasks SET status = 'skipped', updated_at = now() WHERE event_id = :e "
            "AND chapter_id = :c AND plan_artifact_id IS NOT NULL AND plan_artifact_id <> :p "
            "AND NOT (task_type = ANY(:names)) AND status IN ('pending', 'ready')"
        ),
        {"e": event_id, "c": chapter_id, "p": plan_artifact_id, "names": names},
    )
    # A skipped row with no artifact is dead weight that would block the type's unique slot.
    connection.execute(
        sa.text(
            "DELETE FROM tasks WHERE event_id = :e AND chapter_id = :c AND status = 'skipped' "
            "AND artifact_id IS NULL AND task_type = ANY(:names)"
        ),
        {"e": event_id, "c": chapter_id, "names": names},
    )
    existing = {
        r.task_type: r.id
        for r in connection.execute(
            sa.text("SELECT id, task_type FROM tasks WHERE event_id = :e"), {"e": event_id}
        )
    }
    ids = {t: existing.get(t.value, uuid.uuid4()) for t in by_type}
    for task_type, planned_task in by_type.items():
        task_spec = spec(task_type)
        due = (
            days_before(event.starts_at, planned_task.due_offset_days, event.tz)
            if planned_task.due_offset_days is not None
            else None
        )
        connection.execute(
            sa.text(
                "INSERT INTO tasks (id, chapter_id, event_id, stage, kind, task_type, name, "
                "due_at, depends_on, plan_artifact_id) VALUES (:id, :c, :e, :stage, "
                "CAST(:kind AS task_kind), :t, :name, :due, :deps, :p) "
                "ON CONFLICT (event_id, task_type) DO UPDATE SET depends_on = EXCLUDED.depends_on, "
                "plan_artifact_id = EXCLUDED.plan_artifact_id, due_at = EXCLUDED.due_at, "
                "updated_at = now()"
            ),
            {
                "id": ids[task_type],
                "c": chapter_id,
                "e": event_id,
                "stage": int(task_spec.stage),
                "kind": task_spec.kind.value,
                "t": task_type.value,
                "name": label(task_type),
                "due": due,
                "deps": [ids[d] for d in sorted(planned_task.depends_on, key=lambda x: x.value)],
                "p": plan_artifact_id,
            },
        )
    return len(by_type)
