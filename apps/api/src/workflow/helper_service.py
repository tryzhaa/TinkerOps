"""The API side of the helper handoff (docs/architecture.md, Cloud-to-helper handoff).

The helper polls outbound and never holds database credentials: it calls these
functions through the token-protected endpoints. A job is claimed atomically in SQL;
its task moves with it, so the UI can say "waiting for the helper" truthfully.
"""

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from workflow import spans
from workflow.approvals import create_version
from workflow.engine import load_tasks, set_task, settle
from workflow.enums import TaskStatus
from workflow.jobs import claim_next_helper_job
from workflow.retry import DEFAULT_RETRY_POLICY, RetryPolicy
from workflow.storage import Storage, new_key

OFFLINE_AFTER = timedelta(minutes=2)  # four missed 30-second heartbeats
WAIT_WARNING_AFTER = timedelta(minutes=15)  # docs/architecture.md, timeout warning
# The helper must be the same major version and at least this minor version.
MIN_HELPER_VERSION = (1, 0)


def parse_version(text: str) -> tuple[int, int] | None:
    try:
        major, minor, *_ = text.split(".")
        return int(major), int(minor)
    except ValueError:
        return None


def is_compatible(version: str) -> bool:
    parsed = parse_version(version)
    return (
        parsed is not None and parsed[0] == MIN_HELPER_VERSION[0] and parsed >= MIN_HELPER_VERSION
    )


def heartbeat(connection: Connection, chapter_id: uuid.UUID, version: str, now: datetime) -> None:
    connection.execute(
        sa.text(
            "INSERT INTO helper_status (chapter_id, last_seen, version) VALUES (:c, :n, :v) "
            "ON CONFLICT (chapter_id) DO UPDATE SET last_seen = :n, version = :v"
        ),
        {"c": chapter_id, "n": now, "v": version},
    )


@dataclass(frozen=True)
class HelperState:
    state: str  # "online" | "offline" | "needs_update" | "never_seen"
    version: str | None
    waiting_too_long: bool


def status(
    connection: Connection, chapter_id: uuid.UUID, now: datetime | None = None
) -> HelperState:
    now = now or datetime.now(UTC)
    row = connection.execute(
        sa.text("SELECT last_seen, version FROM helper_status WHERE chapter_id = :c"),
        {"c": chapter_id},
    ).one_or_none()
    waiting = connection.execute(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM helper_jobs WHERE chapter_id = :c AND status = 'queued' "
            "AND created_at < :t)"
        ),
        {"c": chapter_id, "t": now - WAIT_WARNING_AFTER},
    ).scalar_one()
    if row is None:
        return HelperState("never_seen", None, bool(waiting))
    if not is_compatible(row.version):
        return HelperState("needs_update", row.version, bool(waiting))
    online = now - row.last_seen < OFFLINE_AFTER
    return HelperState("online" if online else "offline", row.version, bool(waiting))


def enqueue(
    connection: Connection,
    chapter_id: uuid.UUID,
    task_id: uuid.UUID,
    kind: str,
    payload: dict[str, Any],
) -> uuid.UUID:
    """Queue a job and park its task as waiting for the helper."""
    job_id = connection.execute(
        sa.text(
            "INSERT INTO helper_jobs (chapter_id, task_id, kind, payload) "
            "VALUES (:c, :t, CAST(:k AS helper_job_kind), CAST(:p AS jsonb)) RETURNING id"
        ),
        {"c": chapter_id, "t": task_id, "k": kind, "p": json.dumps(payload)},
    ).scalar_one()
    set_task(connection, task_id, TaskStatus.BLOCKED_ON_HELPER)
    return job_id


def claim(connection: Connection, chapter_id: uuid.UUID, now: datetime) -> dict[str, Any] | None:
    job = claim_next_helper_job(connection, chapter_id, now)
    if job is None:
        return None
    set_task(connection, job.task_id, TaskStatus.RUNNING)
    spans.helper_event(
        job.payload, "helper_job", job_kind=job.kind, state="claimed", attempt=job.attempts
    )
    return {"id": str(job.id), "kind": job.kind, "payload": job.payload, "attempts": job.attempts}


def complete(
    connection: Connection,
    chapter_id: uuid.UUID,
    job_id: uuid.UUID,
    data: bytes,
    storage: Storage,
    now: datetime,
) -> uuid.UUID:
    """Store the rendered file, attach it as a new pending artifact, and finish the job."""
    job = connection.execute(
        sa.text(
            "SELECT id, task_id, kind::text AS kind, payload, status::text AS status "
            "FROM helper_jobs WHERE id = :j AND chapter_id = :c FOR UPDATE"
        ),
        {"j": job_id, "c": chapter_id},
    ).one_or_none()
    if job is None or job.status not in ("claimed", "running"):
        raise LookupError("no such job in progress")
    payload = job.payload
    event_id = uuid.UUID(payload["event_id"])
    from common.constants import ArtifactKind

    kind = ArtifactKind(payload["artifact_kind"])
    path = storage.put(new_key(event_id, kind.value, payload.get("format", "pdf")), data)
    artifact_id, _ = create_version(
        connection,
        chapter_id,
        event_id,
        kind,
        {"filename": payload.get("filename"), "bytes": len(data), "job": str(job_id)},
        created_by="agent",
        source="rule",
        task_id=job.task_id,
        storage_path=path,
    )
    connection.execute(
        sa.text(
            "UPDATE helper_jobs SET status = 'done', finished_at = :n, "
            "result = CAST(:r AS jsonb) WHERE id = :j"
        ),
        {"n": now, "j": job_id, "r": json.dumps({"artifact_id": str(artifact_id)})},
    )
    spans.helper_event(payload, "helper_job", job_kind=job.kind, state="done")
    return artifact_id


def touch(connection: Connection, chapter_id: uuid.UUID, job_id: uuid.UUID, now: datetime) -> None:
    """A sign of life from a long job (the lead may take minutes to enter an OTP)."""
    changed = connection.execute(
        sa.text(
            "UPDATE helper_jobs SET heartbeat_at = :n WHERE id = :j AND chapter_id = :c "
            "AND status IN ('claimed', 'running')"
        ),
        {"n": now, "j": job_id, "c": chapter_id},
    ).rowcount
    if not changed:
        raise LookupError("no such job in progress")


def complete_portal(
    connection: Connection,
    chapter_id: uuid.UUID,
    job_id: uuid.UUID,
    result: dict[str, Any],
    now: datetime,
) -> str:
    """Record what the helper saw after the lead submitted.

    `result` holds only field names that differ, never the values read back, so
    nothing the portal showed is stored beyond what the lead already approved.
    """
    job = connection.execute(
        sa.text(
            "SELECT task_id FROM helper_jobs WHERE id = :j AND chapter_id = :c "
            "AND kind = 'portal_fill' AND status IN ('claimed', 'running') FOR UPDATE"
        ),
        {"j": job_id, "c": chapter_id},
    ).one_or_none()
    if job is None:
        raise LookupError("no such job in progress")
    differs = [str(k) for k in result.get("differs", [])]
    submitted = bool(result.get("submitted"))
    clean = {"submitted": submitted, "differs": differs}
    connection.execute(
        sa.text(
            "UPDATE helper_jobs SET status = 'done', finished_at = :n, "
            "result = CAST(:r AS jsonb) WHERE id = :j"
        ),
        {"n": now, "j": job_id, "r": json.dumps(clean)},
    )
    if submitted and not differs:
        set_task(connection, job.task_id, TaskStatus.DONE)
        return "done"
    reason = (
        "the form was not submitted before the helper gave up"
        if not submitted
        else "the portal shows different values for: " + ", ".join(differs)
    )
    set_task(connection, job.task_id, TaskStatus.NEEDS_HUMAN, last_error=reason)
    return "needs_human"


def done_by_hand(connection: Connection, chapter_id: uuid.UUID, task_id: uuid.UUID) -> None:
    """The lead registered it themselves: close the task and stop any waiting job."""
    connection.execute(
        sa.text(
            "UPDATE helper_jobs SET status = 'failed', finished_at = now(), "
            "error = 'done by hand' WHERE task_id = :t AND chapter_id = :c "
            "AND status IN ('queued', 'claimed', 'running')"
        ),
        {"t": task_id, "c": chapter_id},
    )
    set_task(connection, task_id, TaskStatus.DONE)


def fail(
    connection: Connection,
    chapter_id: uuid.UUID,
    job_id: uuid.UUID,
    error: str,
    now: datetime,
    policy: RetryPolicy = DEFAULT_RETRY_POLICY,
) -> str:
    """Record a failed attempt: retry later, or fail the task once attempts are used."""
    job = connection.execute(
        sa.text(
            "SELECT task_id, attempts, payload FROM helper_jobs WHERE id = :j AND chapter_id = :c "
            "AND status IN ('claimed', 'running') FOR UPDATE"
        ),
        {"j": job_id, "c": chapter_id},
    ).one_or_none()
    if job is None:
        raise LookupError("no such job in progress")
    # The class of error only, never its text: a page's contents could be in it.
    short = error[:80]
    if policy.exhausted(job.attempts):
        connection.execute(
            sa.text(
                "UPDATE helper_jobs SET status = 'failed', finished_at = :n, error = :e "
                "WHERE id = :j"
            ),
            {"n": now, "e": short, "j": job_id},
        )
        set_task(connection, job.task_id, TaskStatus.FAILED, last_error=short)
        spans.helper_event(job.payload, "helper_job", state="failed", attempt=job.attempts)
        return "failed"
    connection.execute(
        sa.text(
            "UPDATE helper_jobs SET status = 'queued', claimed_at = NULL, heartbeat_at = NULL, "
            "error = :e WHERE id = :j"
        ),
        {"e": short, "j": job_id},
    )
    set_task(connection, job.task_id, TaskStatus.BLOCKED_ON_HELPER)
    spans.helper_event(job.payload, "helper_job", state="retry", attempt=job.attempts)
    return "retry"


def reconcile(connection: Connection) -> int:
    """Bring tasks back in line with their jobs after a requeue or an exhausted job."""
    changed = 0
    for row in connection.execute(
        sa.text(
            "SELECT t.id, t.status::text AS status, j.status::text AS job_status, j.error "
            "FROM tasks t JOIN helper_jobs j ON j.task_id = t.id "
            "WHERE t.status IN ('running', 'blocked_on_helper') "
            "AND j.id = (SELECT id FROM helper_jobs WHERE task_id = t.id "
            "ORDER BY created_at DESC LIMIT 1)"
        )
    ).all():
        if row.job_status == "failed":
            set_task(connection, row.id, TaskStatus.FAILED, last_error=row.error)
            changed += 1
        elif row.job_status == "queued" and row.status == "running":
            set_task(connection, row.id, TaskStatus.BLOCKED_ON_HELPER)
            changed += 1
    return changed


def tasks_of(connection: Connection, event_id: uuid.UUID, chapter_id: uuid.UUID):
    return load_tasks(
        connection, "event_id = :e AND chapter_id = :c", {"e": event_id, "c": chapter_id}
    )


__all__ = ["settle", "tasks_of"]
