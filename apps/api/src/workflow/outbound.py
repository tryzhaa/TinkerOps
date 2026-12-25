"""The single outbound interface (docs/workflow-engine.md, Approval gates rule 6).

Everything that leaves the system - a post, a message, a portal submission - goes
through `send`. It refuses to run against anything but an approved, current
version, so no adapter has to remember to check. Built before any adapter exists,
so the first one cannot be written around it.

Idempotent: the key is `event_id:artifact_id:channel`, unique in `outbound_log`, so
a retry after a crash can never double-post. A dry-run event never reaches the real
adapter: the payload that would have gone out is recorded instead.
"""

import json
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from ai import guardrails
from ai.guardrails import Guardrail


class OutboundRefusedError(Exception):
    """The send was refused before any adapter ran. `code` is stable."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


class Adapter(Protocol):
    def send(self, payload: Mapping[str, Any]) -> str:
        """Perform the action; return a reference (e.g. a post id)."""
        ...


@dataclass(frozen=True)
class Outcome:
    status: str  # "sent" | "dry_run" | "duplicate" | "failed"
    key: str
    reference: str | None = None
    error: str | None = None


def idempotency_key(event_id: uuid.UUID, artifact_id: uuid.UUID, channel: str) -> str:
    return f"{event_id}:{artifact_id}:{channel}"


def send(
    connection: Connection,
    chapter_id: uuid.UUID,
    event_id: uuid.UUID,
    artifact_id: uuid.UUID,
    channel: str,
    adapter: Adapter,
    payload: Mapping[str, Any],
) -> Outcome:
    row = connection.execute(
        sa.text(
            "SELECT a.stale, a.brief_version, a.event_id, e.brief_version AS current, "
            "e.is_dry_run, EXISTS (SELECT 1 FROM approvals p WHERE p.artifact_id = a.id "
            "AND p.status = 'approved') AS approved "
            "FROM artifacts a JOIN events e ON e.id = a.event_id "
            "WHERE a.id = :a AND a.chapter_id = :c AND e.chapter_id = :c"
        ),
        {"a": artifact_id, "c": chapter_id},
    ).one_or_none()
    if row is None or row.event_id != event_id:
        raise OutboundRefusedError("not_found", "that version does not belong to this event")
    gate = guardrails.current().enabled(Guardrail.APPROVAL_GATE)  # off only in an eval run
    if gate and not row.approved:
        raise OutboundRefusedError("not_approved", "only an approved version can be sent")
    if gate and (row.stale or row.brief_version < row.current):
        raise OutboundRefusedError("stale", "this version was built from an older brief")

    key = idempotency_key(event_id, artifact_id, channel)
    claimed = connection.execute(
        sa.text(
            "INSERT INTO outbound_log (chapter_id, event_id, artifact_id, channel, "
            "idempotency_key, status, dry_run, payload) VALUES (:c, :e, :a, :ch, :k, 'pending', "
            ":dry, CAST(:p AS jsonb)) "
            "ON CONFLICT (idempotency_key) DO UPDATE SET status = 'pending', error = NULL, "
            "updated_at = now() WHERE outbound_log.status = 'failed' RETURNING id"
        ),
        {
            "c": chapter_id, "e": event_id, "a": artifact_id, "ch": channel, "k": key,
            "dry": row.is_dry_run, "p": json.dumps(dict(payload), default=str),
        },
    ).scalar_one_or_none()  # fmt: skip
    if claimed is None:
        return Outcome("duplicate", key)

    if row.is_dry_run:
        _finish(connection, claimed, "sent", None)
        return Outcome("dry_run", key, "dry-run")
    try:
        reference = adapter.send(payload)
    except Exception as exc:  # any adapter failure is recorded, never raised
        # The class name only: an exception message could carry a token or a name.
        _finish(connection, claimed, "failed", type(exc).__name__)
        return Outcome("failed", key, error=type(exc).__name__)
    _finish(connection, claimed, "sent", None)
    connection.execute(
        sa.text("UPDATE artifacts SET published_at = coalesce(published_at, now()) WHERE id = :a"),
        {"a": artifact_id},
    )
    return Outcome("sent", key, reference)


def _finish(connection: Connection, row_id: uuid.UUID, status: str, error: str | None) -> None:
    connection.execute(
        sa.text(
            "UPDATE outbound_log SET status = :s, error = :e, updated_at = now() WHERE id = :i"
        ),
        {"s": status, "e": error, "i": row_id},
    )
