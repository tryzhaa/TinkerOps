"""The state machine's steps: task status changes and what they release.

This is the only code that writes task status once a task exists, so the rules
(docs/workflow-engine.md) live in one place. Everything here runs as the service,
scoped to one chapter.
"""

import uuid
from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from workflow.checklist import seed_checklist
from workflow.enums import TaskKind, TaskStatus
from workflow.transitions import require_transition, tasks_now_ready


@dataclass(frozen=True)
class Task:
    id: uuid.UUID
    status: TaskStatus
    kind: TaskKind
    depends_on: tuple[uuid.UUID, ...]
    task_type: str = ""


def load_tasks(connection: Connection, where: str, params: dict[str, Any]) -> list[Task]:
    rows = connection.execute(
        sa.text(
            f"SELECT id, status::text s, kind::text k, depends_on, task_type "
            f"FROM tasks WHERE {where}"
        ),
        params,
    )
    return [
        Task(r.id, TaskStatus(r.s), TaskKind(r.k), tuple(r.depends_on), r.task_type) for r in rows
    ]


def tasks_for_artifact(connection: Connection, artifact_id: uuid.UUID) -> list[Task]:
    return load_tasks(connection, "artifact_id = :a", {"a": artifact_id})


def set_task(
    connection: Connection,
    task_id: uuid.UUID,
    target: TaskStatus,
    *,
    artifact_id: uuid.UUID | None = None,
    last_error: str | None = None,
) -> None:
    current = TaskStatus(
        connection.execute(
            sa.text("SELECT status::text FROM tasks WHERE id = :t FOR UPDATE"), {"t": task_id}
        ).scalar_one()
    )
    require_transition(current, target)
    connection.execute(
        sa.text(
            "UPDATE tasks SET status = CAST(:s AS task_status), "
            "artifact_id = coalesce(:a, artifact_id), last_error = :err, updated_at = now() "
            "WHERE id = :t"
        ),
        {"s": target.value, "a": artifact_id, "err": last_error, "t": task_id},
    )


def plan_approved(connection: Connection, event_id: uuid.UUID) -> bool:
    return bool(
        connection.execute(
            sa.text(
                "SELECT EXISTS (SELECT 1 FROM artifacts a JOIN approvals p ON p.artifact_id = a.id "
                "JOIN events e ON e.id = a.event_id WHERE a.event_id = :e AND a.kind = 'plan' "
                "AND p.status = 'approved' AND NOT a.stale AND a.brief_version <= e.brief_version)"
            ),
            {"e": event_id},
        ).scalar_one()
    )


def advance(connection: Connection, chapter_id: uuid.UUID, event_id: uuid.UUID) -> None:
    """Make dependants ready; complete approval tasks whose inputs are approved.

    An approval-kind task has nothing left to do once what it depends on is done,
    because each of those was approved individually: so it completes itself and
    its own dependants are released in the next pass.
    """
    plan_ok = plan_approved(connection, event_id)
    while True:
        tasks = load_tasks(
            connection, "event_id = :e AND chapter_id = :c", {"e": event_id, "c": chapter_id}
        )
        by_id = {t.id: t for t in tasks}
        ready = tasks_now_ready(
            {t.id: t.status for t in tasks},
            {t.id: t.depends_on for t in tasks},
            plan_approved=plan_ok,
        )
        if not ready:
            return
        for task_id in ready:
            set_task(connection, task_id, TaskStatus.READY)
            if by_id[task_id].kind is TaskKind.APPROVAL:
                set_task(connection, task_id, TaskStatus.RUNNING)
                set_task(connection, task_id, TaskStatus.DONE)


# Deterministic tasks the engine runs itself, with no agent and no helper.
_INLINE_TYPES = ("checklist_seed",)


def run_inline(connection: Connection, chapter_id: uuid.UUID, event_id: uuid.UUID) -> bool:
    """Run ready inline tasks. Returns whether any ran, so `settle` knows to look again."""
    ran = False
    for task in load_tasks(
        connection,
        "event_id = :e AND chapter_id = :c AND status = 'ready' AND task_type = ANY(:t)",
        {"e": event_id, "c": chapter_id, "t": list(_INLINE_TYPES)},
    ):
        set_task(connection, task.id, TaskStatus.RUNNING)
        seed_checklist(connection, chapter_id, event_id)  # idempotent
        set_task(connection, task.id, TaskStatus.DONE)
        ran = True
    return ran


def settle(connection: Connection, chapter_id: uuid.UUID, event_id: uuid.UUID) -> None:
    """Release what can run, run what the engine runs itself, repeat until stable."""
    while True:
        advance(connection, chapter_id, event_id)
        if not run_inline(connection, chapter_id, event_id):
            return
