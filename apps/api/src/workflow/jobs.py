"""Helper-job claiming and requeue, thin wrappers over the SQL functions in migration 0002.

The atomicity lives in the database (`FOR UPDATE SKIP LOCKED`), not here, so it
holds however many API instances or helpers race. These wrappers exist so the
rest of the code never writes that SQL by hand.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from workflow.retry import DEFAULT_RETRY_POLICY, RetryPolicy


@dataclass(frozen=True)
class ClaimedJob:
    id: uuid.UUID
    task_id: uuid.UUID
    kind: str
    payload: dict[str, object]
    attempts: int


def claim_next_helper_job(
    connection: Connection, chapter_id: uuid.UUID, now: datetime
) -> ClaimedJob | None:
    """Atomically claim the oldest queued job, or None when the queue is empty."""
    row = connection.execute(
        sa.text(
            "SELECT id, task_id, kind::text, payload, attempts FROM claim_next_helper_job(:c, :n)"
        ),
        {"c": chapter_id, "n": now},
    ).one()
    # A function returning a composite yields a row of NULLs when nothing was claimed.
    if row.id is None:
        return None
    return ClaimedJob(
        id=row.id, task_id=row.task_id, kind=row.kind, payload=row.payload, attempts=row.attempts
    )


def requeue_silent_helper_jobs(
    connection: Connection, now: datetime, policy: RetryPolicy = DEFAULT_RETRY_POLICY
) -> int:
    """Requeue jobs claimed and silent for the policy's window; fail those out of attempts."""
    affected = connection.execute(
        sa.text("SELECT requeue_silent_helper_jobs(:n, :silent, :max)"),
        {"n": now, "silent": policy.stale_claim_after, "max": policy.max_attempts},
    ).scalar_one()
    return int(affected)
