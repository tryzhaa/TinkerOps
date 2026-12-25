"""Artifact versions and the approval gate (docs/workflow-engine.md, Approval gates).

Runs as the service, scoped to one chapter; the route has already checked the
caller is the lead, the sole approver. Each function does one decision and leaves
the database consistent: a version, its approval row and its task move together.

An approved version is locked by a database trigger. Changing it means a new
version and a new approval, never an edit in place.
"""

import json
import uuid
from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from common.constants import ArtifactKind
from workflow.constraints import TEXT_KINDS, check_text
from workflow.enums import TaskKind, TaskStatus
from workflow.transitions import require_transition, tasks_now_ready


class ApprovalError(Exception):
    """A decision was refused. `code` is stable enough to assert on and show."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class Pending:
    approval_id: uuid.UUID
    artifact_id: uuid.UUID
    event_id: uuid.UUID
    kind: ArtifactKind
    version: int
    stale: bool
    content: dict[str, Any]
    created_by: str
    event_brief_version: int
    brief_version: int

    @property
    def is_stale(self) -> bool:
        return self.stale or self.brief_version < self.event_brief_version


def load(connection: Connection, chapter_id: uuid.UUID, approval_id: uuid.UUID) -> Pending:
    row = connection.execute(
        sa.text(
            "SELECT p.id AS approval_id, p.status::text AS status, a.id AS artifact_id, "
            "a.event_id, a.kind::text AS kind, a.version, a.stale, a.content, a.created_by, "
            "a.brief_version, e.brief_version AS event_brief_version "
            "FROM approvals p JOIN artifacts a ON a.id = p.artifact_id "
            "JOIN events e ON e.id = a.event_id "
            "WHERE p.id = :p AND p.chapter_id = :c"
        ),
        {"p": approval_id, "c": chapter_id},
    ).one_or_none()
    if row is None:
        raise ApprovalError("not_found", "no such approval")
    if row.status != "pending":
        raise ApprovalError("not_pending", f"this approval is already {row.status}")
    return Pending(
        row.approval_id, row.artifact_id, row.event_id, ArtifactKind(row.kind), row.version,
        row.stale, row.content, row.created_by, row.event_brief_version, row.brief_version,
    )  # fmt: skip


def text_of(content: dict[str, Any]) -> str:
    return str(content.get("text", ""))


def create_version(
    connection: Connection,
    chapter_id: uuid.UUID,
    event_id: uuid.UUID,
    kind: ArtifactKind,
    content: dict[str, Any],
    *,
    created_by: str,
    source: str,
    prompt_version: str | None = None,
    parent_id: uuid.UUID | None = None,
    task_id: uuid.UUID | None = None,
) -> tuple[uuid.UUID, uuid.UUID]:
    """A new version built from the event's current brief, with a pending approval.

    If `task_id` is given, the task is linked to the version and waits for approval.
    """
    brief_version = connection.execute(
        sa.text("SELECT brief_version FROM events WHERE id = :e AND chapter_id = :c FOR UPDATE"),
        {"e": event_id, "c": chapter_id},
    ).scalar_one()
    version = connection.execute(
        sa.text(
            "SELECT coalesce(max(version), 0) + 1 FROM artifacts "
            "WHERE event_id = :e AND kind = CAST(:k AS artifact_kind)"
        ),
        {"e": event_id, "k": kind.value},
    ).scalar_one()
    artifact_id = connection.execute(
        sa.text(
            "INSERT INTO artifacts (chapter_id, event_id, kind, version, parent_artifact_id, "
            "content, brief_version, created_by, prompt_version, source) VALUES (:c, :e, "
            "CAST(:k AS artifact_kind), :v, :parent, CAST(:content AS jsonb), :b, :by, :pv, "
            "CAST(:src AS artifact_source)) RETURNING id"
        ),
        {
            "c": chapter_id, "e": event_id, "k": kind.value, "v": version, "parent": parent_id,
            "content": json.dumps(content), "b": brief_version, "by": created_by,
            "pv": prompt_version, "src": source,
        },
    ).scalar_one()  # fmt: skip
    approval_id = connection.execute(
        sa.text(
            "INSERT INTO approvals (chapter_id, artifact_id, prompt_version) "
            "VALUES (:c, :a, :pv) RETURNING id"
        ),
        {"c": chapter_id, "a": artifact_id, "pv": prompt_version},
    ).scalar_one()
    if task_id is not None:
        _set_task(connection, task_id, TaskStatus.AWAITING_APPROVAL, artifact_id=artifact_id)
    return artifact_id, approval_id


def approve(
    connection: Connection, chapter_id: uuid.UUID, approval_id: uuid.UUID, lead_id: uuid.UUID
) -> None:
    pending = load(connection, chapter_id, approval_id)
    if pending.is_stale:
        raise ApprovalError(
            "stale", "this draft was built from an older brief; it cannot be approved"
        )
    if pending.kind in TEXT_KINDS:
        problems = check_text(pending.kind, text_of(pending.content))
        if problems:
            raise ApprovalError("fails_checks", " ".join(problems))
    _decide(connection, approval_id, "approved", lead_id, None)
    for task in _tasks_for_artifact(connection, pending.artifact_id):
        if task.status is TaskStatus.AWAITING_APPROVAL:
            _set_task(connection, task.id, TaskStatus.DONE)
    advance(connection, chapter_id, pending.event_id)


def request_redraft(
    connection: Connection,
    chapter_id: uuid.UUID,
    approval_id: uuid.UUID,
    lead_id: uuid.UUID,
    feedback: str,
) -> None:
    """Ask for a new version. The owning agent re-runs with this feedback in context."""
    if not feedback.strip():
        raise ApprovalError("needs_feedback", "say what should change")
    pending = load(connection, chapter_id, approval_id)
    _decide(connection, approval_id, "changes_requested", lead_id, feedback.strip())
    for task in _tasks_for_artifact(connection, pending.artifact_id):
        if task.status is TaskStatus.AWAITING_APPROVAL:
            _set_task(connection, task.id, TaskStatus.READY)


def lead_edit(
    connection: Connection,
    chapter_id: uuid.UUID,
    approval_id: uuid.UUID,
    lead_id: uuid.UUID,
    text: str,
) -> tuple[uuid.UUID, uuid.UUID]:
    """The lead rewrites the draft. A new version authored by them, needing approval."""
    pending = load(connection, chapter_id, approval_id)
    if pending.kind not in TEXT_KINDS:
        raise ApprovalError("not_editable", "only text drafts can be edited by hand")
    _decide(connection, approval_id, "changes_requested", lead_id, "edited by the lead")
    new_artifact, new_approval = create_version(
        connection, chapter_id, pending.event_id, pending.kind,
        {**pending.content, "text": text.strip()},
        created_by=str(lead_id), source="user", parent_id=pending.artifact_id,
    )  # fmt: skip
    for task in _tasks_for_artifact(connection, pending.artifact_id):
        connection.execute(
            sa.text("UPDATE tasks SET artifact_id = :a, updated_at = now() WHERE id = :t"),
            {"a": new_artifact, "t": task.id},
        )
    return new_artifact, new_approval


def reject(
    connection: Connection,
    chapter_id: uuid.UUID,
    approval_id: uuid.UUID,
    lead_id: uuid.UUID,
    reason: str,
) -> None:
    """Fail the task outright. Rarely what is wanted: a redraft usually is."""
    if not reason.strip():
        raise ApprovalError("needs_reason", "say why")
    pending = load(connection, chapter_id, approval_id)
    _decide(connection, approval_id, "rejected", lead_id, reason.strip())
    for task in _tasks_for_artifact(connection, pending.artifact_id):
        if task.status is TaskStatus.AWAITING_APPROVAL:
            _set_task(connection, task.id, TaskStatus.FAILED, last_error=reason.strip())


# -- the state machine's steps ------------------------------------------------


@dataclass(frozen=True)
class _Task:
    id: uuid.UUID
    status: TaskStatus
    kind: TaskKind
    depends_on: tuple[uuid.UUID, ...]


def _tasks(connection: Connection, where: str, params: dict[str, Any]) -> list[_Task]:
    rows = connection.execute(
        sa.text(f"SELECT id, status::text s, kind::text k, depends_on FROM tasks WHERE {where}"),
        params,
    )
    return [_Task(r.id, TaskStatus(r.s), TaskKind(r.k), tuple(r.depends_on)) for r in rows]


def _tasks_for_artifact(connection: Connection, artifact_id: uuid.UUID) -> list[_Task]:
    return _tasks(connection, "artifact_id = :a", {"a": artifact_id})


def _set_task(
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


def _plan_approved(connection: Connection, event_id: uuid.UUID) -> bool:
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
    plan_ok = _plan_approved(connection, event_id)
    while True:
        tasks = _tasks(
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
            _set_task(connection, task_id, TaskStatus.READY)
            if by_id[task_id].kind is TaskKind.APPROVAL:
                _set_task(connection, task_id, TaskStatus.RUNNING)
                _set_task(connection, task_id, TaskStatus.DONE)


def _decide(
    connection: Connection,
    approval_id: uuid.UUID,
    status: str,
    lead_id: uuid.UUID,
    note: str | None,
) -> None:
    connection.execute(
        sa.text(
            "UPDATE approvals SET status = CAST(:s AS approval_status), decided_by = :u, "
            "decided_at = now(), note = :n, updated_at = now() WHERE id = :p"
        ),
        {"s": status, "u": lead_id, "n": note, "p": approval_id},
    )
    connection.execute(
        sa.text(
            "INSERT INTO audit_log (chapter_id, actor_id, action, entity, entity_id, details) "
            "SELECT chapter_id, :u, :act, 'approval', id, CAST(:d AS jsonb) FROM approvals "
            "WHERE id = :p"
        ),
        {"u": lead_id, "act": f"approval.{status}", "p": approval_id, "d": json.dumps({})},
    )
