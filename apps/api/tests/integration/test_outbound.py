"""The single outbound interface: nothing leaves unless approved and current."""

import uuid
from collections.abc import Mapping
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Connection

from common.constants import ArtifactKind as K
from common.constants import Role
from tests.conftest import CHAPTER_ID, make_profile
from tests.factories import make_event
from workflow import approvals, outbound
from workflow.outbound import OutboundRefusedError

pytestmark = pytest.mark.integration


class Recorder:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[Mapping[str, Any]] = []
        self.fail = fail

    def send(self, payload: Mapping[str, Any]) -> str:
        if self.fail:
            raise RuntimeError("token abc123 rejected")
        self.sent.append(payload)
        return "post-1"


def approved_caption(db: Connection, event: uuid.UUID) -> uuid.UUID:
    artifact, approval = approvals.create_version(
        db, CHAPTER_ID, event, K.CAPTION_INSTAGRAM, {"text": "Join us"},
        created_by="agent", source="agent",
    )  # fmt: skip
    approvals.approve(db, CHAPTER_ID, approval, make_profile(db, Role.LEAD))
    return artifact


def go(db, event, artifact, adapter, channel="instagram"):
    return outbound.send(db, CHAPTER_ID, event, artifact, channel, adapter, {"text": "Join us"})


def test_an_unapproved_version_is_refused_and_the_adapter_never_runs(db: Connection) -> None:
    event = make_event(db)
    artifact, _ = approvals.create_version(
        db,
        CHAPTER_ID,
        event,
        K.CAPTION_INSTAGRAM,
        {"text": "Hi"},
        created_by="agent",
        source="agent",
    )
    adapter = Recorder()
    with pytest.raises(OutboundRefusedError) as error:
        go(db, event, artifact, adapter)
    assert error.value.code == "not_approved" and adapter.sent == []


def test_a_version_made_stale_after_approval_is_refused(db: Connection) -> None:
    event = make_event(db)
    artifact = approved_caption(db, event)
    db.execute(sa.text("UPDATE events SET title = 'Moved' WHERE id = :e"), {"e": event})
    adapter = Recorder()
    with pytest.raises(OutboundRefusedError) as error:
        go(db, event, artifact, adapter)
    assert error.value.code == "stale" and adapter.sent == []


def test_a_version_cannot_be_sent_for_a_different_event(db: Connection) -> None:
    artifact = approved_caption(db, make_event(db))
    with pytest.raises(OutboundRefusedError) as error:
        go(db, make_event(db), artifact, Recorder())
    assert error.value.code == "not_found"


def test_an_approved_current_version_is_sent_once_and_marked_published(db: Connection) -> None:
    event = make_event(db)
    artifact = approved_caption(db, event)
    adapter = Recorder()
    first = go(db, event, artifact, adapter)
    again = go(db, event, artifact, adapter)
    assert (first.status, first.reference) == ("sent", "post-1")
    assert again.status == "duplicate" and len(adapter.sent) == 1
    assert db.execute(
        sa.text("SELECT published_at IS NOT NULL FROM artifacts WHERE id = :a"), {"a": artifact}
    ).scalar_one()


def test_the_same_version_may_go_to_a_second_channel(db: Connection) -> None:
    event = make_event(db)
    artifact = approved_caption(db, event)
    adapter = Recorder()
    go(db, event, artifact, adapter, "instagram")
    assert go(db, event, artifact, adapter, "linkedin").status == "sent"


def test_a_failed_send_is_recorded_without_the_error_text_and_can_be_retried(
    db: Connection,
) -> None:
    event = make_event(db)
    artifact = approved_caption(db, event)
    failed = go(db, event, artifact, Recorder(fail=True))
    assert failed.status == "failed" and failed.error == "RuntimeError"
    stored = db.execute(sa.text("SELECT error, status FROM outbound_log")).one()
    assert "abc123" not in str(stored) and stored.status == "failed"
    assert (
        db.execute(
            sa.text("SELECT published_at FROM artifacts WHERE id = :a"), {"a": artifact}
        ).scalar_one()
        is None
    )
    assert go(db, event, artifact, Recorder()).status == "sent"


def test_a_dry_run_event_never_reaches_the_adapter_and_logs_the_payload(db: Connection) -> None:
    event = make_event(db)
    db.execute(sa.text("UPDATE events SET is_dry_run = true WHERE id = :e"), {"e": event})
    artifact = approved_caption(db, event)
    adapter = Recorder()
    outcome = go(db, event, artifact, adapter)
    assert outcome.status == "dry_run" and adapter.sent == []
    row = db.execute(sa.text("SELECT dry_run, payload FROM outbound_log")).one()
    assert row.dry_run is True and row.payload == {"text": "Join us"}
    assert (
        db.execute(
            sa.text("SELECT published_at FROM artifacts WHERE id = :a"), {"a": artifact}
        ).scalar_one()
        is None
    )  # a rehearsal publishes nothing
