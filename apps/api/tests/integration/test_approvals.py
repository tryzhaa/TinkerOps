"""Artifact versions, the approval gate and task advancement, at the service level."""

import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError

from common.constants import ArtifactKind as K
from common.constants import Role
from tests.conftest import CHAPTER_ID, make_chapter, make_profile
from tests.factories import make_event
from workflow import approvals
from workflow.approvals import ApprovalError

pytestmark = pytest.mark.integration


def task(
    db: Connection, event: uuid.UUID, task_type: str, kind: str, status: str, after: tuple = ()
) -> uuid.UUID:
    return db.execute(
        sa.text(
            "INSERT INTO tasks (chapter_id, event_id, stage, kind, task_type, name, status, "
            "depends_on) VALUES (:c, :e, 0, CAST(:k AS task_kind), :t, :t, "
            "CAST(:s AS task_status), :d) RETURNING id"
        ),
        {"c": CHAPTER_ID, "e": event, "t": task_type, "k": kind, "s": status, "d": list(after)},
    ).scalar_one()


def status(db: Connection, task_id: uuid.UUID) -> str:
    return db.execute(
        sa.text("SELECT status::text FROM tasks WHERE id = :t"), {"t": task_id}
    ).scalar_one()


def draft(
    db: Connection, event: uuid.UUID, task_id=None, kind=K.LETTER_TEXT, text="Dear Principal"
):
    return approvals.create_version(
        db, CHAPTER_ID, event, kind, {"text": text},
        created_by="agent", source="agent", prompt_version="letter@1", task_id=task_id,
    )  # fmt: skip


def test_a_new_version_gets_a_pending_approval_and_holds_its_task(db: Connection) -> None:
    event = make_event(db)
    running = task(db, event, "draft_letter", "agent", "running")
    artifact, approval = draft(db, event, running)
    assert status(db, running) == "awaiting_approval"
    row = db.execute(
        sa.text("SELECT status::text s FROM approvals WHERE id = :a"), {"a": approval}
    ).one()
    assert row.s == "pending"
    assert db.execute(
        sa.text("SELECT version, brief_version FROM artifacts WHERE id = :a"), {"a": artifact}
    ).one() == (1, 1)


def test_version_numbers_count_up_per_kind(db: Connection) -> None:
    event = make_event(db)
    draft(db, event)
    draft(db, event)
    other = draft(db, event, kind=K.POST_LINKEDIN)[0]
    versions = db.execute(
        sa.text("SELECT version FROM artifacts WHERE id = :a"), {"a": other}
    ).scalar_one()
    assert versions == 1
    assert (
        db.execute(
            sa.text(
                "SELECT max(version) FROM artifacts WHERE kind = 'letter_text' AND event_id = :e"
            ),
            {"e": event},
        ).scalar_one()
        == 2
    )


def test_approving_records_who_and_locks_the_version(db: Connection) -> None:
    lead = make_profile(db, Role.LEAD)
    event = make_event(db)
    running = task(db, event, "draft_letter", "agent", "running")
    artifact, approval = draft(db, event, running)
    approvals.approve(db, CHAPTER_ID, approval, lead)
    row = db.execute(
        sa.text("SELECT status::text s, decided_by FROM approvals WHERE id = :a"), {"a": approval}
    ).one()
    assert (row.s, row.decided_by) == ("approved", lead)
    assert status(db, running) == "done"
    with pytest.raises(DBAPIError, match="locked"), db.begin_nested():
        db.execute(sa.text("UPDATE artifacts SET content = '{}' WHERE id = :a"), {"a": artifact})


def test_a_decided_approval_cannot_be_decided_again(db: Connection) -> None:
    lead = make_profile(db, Role.LEAD)
    event = make_event(db)
    _, approval = draft(db, event)
    approvals.approve(db, CHAPTER_ID, approval, lead)
    with pytest.raises(ApprovalError) as error:
        approvals.approve(db, CHAPTER_ID, approval, lead)
    assert error.value.code == "not_pending"


def test_a_stale_draft_cannot_be_approved(db: Connection) -> None:
    lead = make_profile(db, Role.LEAD)
    event = make_event(db)
    artifact, approval = draft(db, event)
    db.execute(sa.text("UPDATE artifacts SET stale = true WHERE id = :a"), {"a": artifact})
    with pytest.raises(ApprovalError) as error:
        approvals.approve(db, CHAPTER_ID, approval, lead)
    assert error.value.code == "stale"


def test_a_draft_built_from_an_older_brief_is_stale_even_if_not_flagged(db: Connection) -> None:
    lead = make_profile(db, Role.LEAD)
    event = make_event(db)
    _, approval = draft(db, event)
    db.execute(sa.text("UPDATE events SET title = 'New title' WHERE id = :e"), {"e": event})
    with pytest.raises(ApprovalError) as error:
        approvals.approve(db, CHAPTER_ID, approval, lead)
    assert error.value.code == "stale"


def test_a_caption_over_its_limit_is_caught_again_at_the_gate(db: Connection) -> None:
    lead = make_profile(db, Role.LEAD)
    event = make_event(db)
    _, approval = draft(db, event, kind=K.CAPTION_INSTAGRAM, text="x" * 151)
    with pytest.raises(ApprovalError) as error:
        approvals.approve(db, CHAPTER_ID, approval, lead)
    assert error.value.code == "fails_checks" and "151" in error.value.detail


def test_a_redraft_request_keeps_the_feedback_and_sends_the_task_back(db: Connection) -> None:
    lead = make_profile(db, Role.LEAD)
    event = make_event(db)
    running = task(db, event, "draft_letter", "agent", "running")
    _, approval = draft(db, event, running)
    approvals.request_redraft(db, CHAPTER_ID, approval, lead, "Mention the lab")
    row = db.execute(
        sa.text("SELECT status::text s, note FROM approvals WHERE id = :a"), {"a": approval}
    ).one()
    assert (row.s, row.note) == ("changes_requested", "Mention the lab")
    assert status(db, running) == "ready"
    with pytest.raises(ApprovalError, match="needs_feedback"):
        approvals.request_redraft(db, CHAPTER_ID, draft(db, event)[1], lead, "  ")


def test_a_lead_edit_is_a_new_version_authored_by_the_lead(db: Connection) -> None:
    lead = make_profile(db, Role.LEAD)
    event = make_event(db)
    running = task(db, event, "draft_letter", "agent", "running")
    old, approval = draft(db, event, running)
    new, new_approval = approvals.lead_edit(db, CHAPTER_ID, approval, lead, "Dear Sir")
    row = db.execute(
        sa.text(
            "SELECT version, created_by, source::text s, parent_artifact_id p, "
            "content->>'text' body "
            "FROM artifacts WHERE id = :a"
        ),
        {"a": new},
    ).one()
    assert (row.version, row.created_by, row.s, row.p, row.body) == (
        2,
        str(lead),
        "user",
        old,
        "Dear Sir",
    )
    assert (
        db.execute(
            sa.text("SELECT status::text FROM approvals WHERE id = :a"), {"a": approval}
        ).scalar_one()
        == "changes_requested"
    )
    assert (
        db.execute(
            sa.text("SELECT status::text FROM approvals WHERE id = :a"), {"a": new_approval}
        ).scalar_one()
        == "pending"
    )
    # The task now waits on the new version, not the old one.
    assert db.execute(
        sa.text("SELECT artifact_id, status::text s FROM tasks WHERE id = :t"), {"t": running}
    ).one() == (new, "awaiting_approval")


def test_only_text_drafts_can_be_edited_by_hand(db: Connection) -> None:
    lead = make_profile(db, Role.LEAD)
    event = make_event(db)
    _, approval = approvals.create_version(
        db, CHAPTER_ID, event, K.POSTER_FEED, {"template": "a"}, created_by="agent", source="agent"
    )
    with pytest.raises(ApprovalError, match="not_editable"):
        approvals.lead_edit(db, CHAPTER_ID, approval, lead, "x")


def test_rejecting_fails_the_task_with_the_reason(db: Connection) -> None:
    lead = make_profile(db, Role.LEAD)
    event = make_event(db)
    running = task(db, event, "draft_letter", "agent", "running")
    _, approval = draft(db, event, running)
    approvals.reject(db, CHAPTER_ID, approval, lead, "wrong event")
    row = db.execute(
        sa.text("SELECT status::text s, last_error FROM tasks WHERE id = :t"), {"t": running}
    ).one()
    assert (row.s, row.last_error) == ("failed", "wrong event")


def test_another_chapters_approval_is_invisible(db: Connection) -> None:
    lead = make_profile(db, Role.LEAD)
    event = make_event(db)
    _, approval = draft(db, event)
    with pytest.raises(ApprovalError, match="not_found"):
        approvals.approve(db, make_chapter(db), approval, lead)


def test_nothing_is_ready_until_the_plan_is_approved_and_then_it_cascades(db: Connection) -> None:
    lead = make_profile(db, Role.LEAD)
    event = make_event(db)
    seed = task(db, event, "checklist_seed", "agent", "pending")
    letter = task(db, event, "draft_letter", "agent", "running")
    gate = task(db, event, "approve_letter", "approval", "pending", (letter,))
    render = task(db, event, "render_letter", "integration", "pending", (gate,))

    approvals.advance(db, CHAPTER_ID, event)
    assert status(db, seed) == "pending"  # no approved plan yet

    _, plan_approval = approvals.create_version(
        db, CHAPTER_ID, event, K.PLAN, {"tasks": []}, created_by="agent", source="rule"
    )
    approvals.approve(db, CHAPTER_ID, plan_approval, lead)
    assert status(db, seed) == "ready"

    _, letter_approval = draft(db, event, letter)
    approvals.approve(db, CHAPTER_ID, letter_approval, lead)
    assert status(db, letter) == "done"
    assert status(db, gate) == "done"  # the approval task completes itself
    assert status(db, render) == "ready"  # and releases what waited on it
