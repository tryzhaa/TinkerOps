"""Database-side invariants from migration 0002, tested as the owner (no RLS in play)."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError

from common.constants import Role
from tests.conftest import CHAPTER_ID, make_profile
from tests.factories import make_artifact, make_event, make_helper_job, make_task
from workflow.jobs import claim_next_helper_job, requeue_silent_helper_jobs
from workflow.tick import run_tick

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


def _scalar(db: Connection, sql: str, **params: object) -> object:
    return db.execute(sa.text(sql), params).scalar_one()


class TestEventsTable:
    def test_a_brief_change_increments_brief_version(self, db: Connection) -> None:
        event_id = make_event(db)
        assert _scalar(db, "SELECT brief_version FROM events WHERE id=:i", i=event_id) == 1
        db.execute(
            sa.text("UPDATE events SET starts_at = starts_at + interval '1 hour' WHERE id=:i"),
            {"i": event_id},
        )
        assert _scalar(db, "SELECT brief_version FROM events WHERE id=:i", i=event_id) == 2

    def test_a_non_brief_change_does_not(self, db: Connection) -> None:
        event_id = make_event(db)
        db.execute(
            sa.text("UPDATE events SET stage = 1, status = 'active' WHERE id=:i"), {"i": event_id}
        )
        assert _scalar(db, "SELECT brief_version FROM events WHERE id=:i", i=event_id) == 1

    def test_a_caller_cannot_set_brief_version_directly(self, db: Connection) -> None:
        event_id = make_event(db)
        db.execute(
            sa.text("UPDATE events SET title = 'x', brief_version = 50 WHERE id=:i"),
            {"i": event_id},
        )
        assert _scalar(db, "SELECT brief_version FROM events WHERE id=:i", i=event_id) == 2

    def test_trace_id_is_write_once(self, db: Connection) -> None:
        event_id = make_event(db)
        with pytest.raises(DBAPIError, match="trace_id"):
            db.execute(
                sa.text("UPDATE events SET trace_id = 'changed' WHERE id=:i"), {"i": event_id}
            )

    def test_an_offline_event_needs_a_venue(self, db: Connection) -> None:
        with pytest.raises(DBAPIError, match="events_offline_has_venue"):
            db.execute(
                sa.text("""
                INSERT INTO events (chapter_id, title, event_type, starts_at, mode, mentor_text,
                    target_departments, target_years, budget_amount, trace_id)
                VALUES (:c, 't', 'talk', now(), 'offline', 'm', ARRAY['CSE'], ARRAY['1'], 0, 'x')
                """),
                {"c": CHAPTER_ID},
            )

    def test_an_online_event_needs_a_link_and_no_venue(self, db: Connection) -> None:
        with pytest.raises(DBAPIError, match="events_online_has_link"):
            db.execute(
                sa.text("""
                INSERT INTO events (chapter_id, title, event_type, starts_at, mode, venue_text,
                    mentor_text, target_departments, target_years, budget_amount, trace_id)
                VALUES (:c, 't', 'talk', now(), 'online', 'Lab 2', 'm', ARRAY['CSE'], ARRAY['1'],
                    0, 'x')
                """),
                {"c": CHAPTER_ID},
            )

    def test_a_brief_needs_a_mentor_and_an_audience(self, db: Connection) -> None:
        with pytest.raises(DBAPIError, match="events_has_mentor"):
            db.execute(
                sa.text("""
                INSERT INTO events (chapter_id, title, event_type, starts_at, mode, venue_text,
                    target_departments, target_years, budget_amount, trace_id)
                VALUES (:c, 't', 'talk', now(), 'offline', 'Lab', ARRAY['CSE'], ARRAY['1'], 0, 'x')
                """),
                {"c": CHAPTER_ID},
            )


class TestTasksAndCatalogue:
    def test_a_task_type_outside_the_catalogue_cannot_be_stored(self, db: Connection) -> None:
        event_id = make_event(db)
        with pytest.raises(DBAPIError, match="task_type"):
            make_task(db, event_id, task_type="launch_rocket")

    def test_the_same_job_cannot_appear_twice_in_one_event(self, db: Connection) -> None:
        event_id = make_event(db)
        make_task(db, event_id, task_type="draft_letter")
        with pytest.raises(DBAPIError, match="tasks_event_id_task_type_key"):
            make_task(db, event_id, task_type="draft_letter")


class TestApprovalLocking:
    def _approve(self, db: Connection, artifact_id: uuid.UUID) -> None:
        lead = make_profile(db, Role.LEAD)
        db.execute(
            sa.text(
                "INSERT INTO approvals (chapter_id, artifact_id, status, decided_by, decided_at) "
                "VALUES (:c, :a, 'approved', :u, now())"
            ),
            {"c": CHAPTER_ID, "a": artifact_id, "u": lead},
        )

    def test_an_approved_version_cannot_be_edited(self, db: Connection) -> None:
        artifact_id = make_artifact(db, make_event(db))
        self._approve(db, artifact_id)
        with pytest.raises(DBAPIError, match="approved and locked"):
            db.execute(
                sa.text('UPDATE artifacts SET content = \'{"text": "sneaky"}\' WHERE id=:i'),
                {"i": artifact_id},
            )

    def test_an_approved_version_can_still_be_marked_stale(self, db: Connection) -> None:
        artifact_id = make_artifact(db, make_event(db))
        self._approve(db, artifact_id)
        db.execute(sa.text("UPDATE artifacts SET stale = true WHERE id=:i"), {"i": artifact_id})
        assert _scalar(db, "SELECT stale FROM artifacts WHERE id=:i", i=artifact_id) is True

    def test_an_unapproved_draft_can_be_edited(self, db: Connection) -> None:
        artifact_id = make_artifact(db, make_event(db))
        db.execute(
            sa.text('UPDATE artifacts SET content = \'{"text": "v2"}\' WHERE id=:i'),
            {"i": artifact_id},
        )

    def test_a_decision_must_record_who_and_when(self, db: Connection) -> None:
        artifact_id = make_artifact(db, make_event(db))
        with pytest.raises(DBAPIError, match="approvals_decision_is_recorded"):
            db.execute(
                sa.text(
                    "INSERT INTO approvals (chapter_id, artifact_id, status) "
                    "VALUES (:c, :a, 'approved')"
                ),
                {"c": CHAPTER_ID, "a": artifact_id},
            )


class TestAuditLog:
    def test_it_is_append_only_even_for_the_owner(self, db: Connection) -> None:
        db.execute(
            sa.text(
                "INSERT INTO audit_log (chapter_id, action, entity) VALUES (:c, 'create', 'event')"
            ),
            {"c": CHAPTER_ID},
        )
        # Each attempt in its own savepoint: a failed statement aborts the transaction.
        for statement in ("UPDATE audit_log SET action = 'edited'", "DELETE FROM audit_log"):
            with pytest.raises(DBAPIError, match="append-only"), db.begin_nested():
                db.execute(sa.text(statement))


class TestHelperJobClaiming:
    def _queued(self, db: Connection, count: int = 1) -> list[uuid.UUID]:
        event_id = make_event(db)
        types = ["render_letter", "portal_fill", "render_poster_feed"]
        jobs = []
        for i in range(count):
            task_id = make_task(db, event_id, task_type=types[i], status="blocked_on_helper")
            jobs.append(make_helper_job(db, task_id, created_offset=timedelta(seconds=i)))
        return jobs

    def test_the_oldest_queued_job_is_claimed_first(self, db: Connection) -> None:
        first, _second = self._queued(db, 2)
        claimed = claim_next_helper_job(db, CHAPTER_ID, NOW)
        assert claimed is not None
        assert claimed.id == first
        assert claimed.attempts == 1

    def test_a_job_is_claimed_once(self, db: Connection) -> None:
        self._queued(db, 1)
        assert claim_next_helper_job(db, CHAPTER_ID, NOW) is not None
        assert claim_next_helper_job(db, CHAPTER_ID, NOW) is None

    def test_an_empty_queue_claims_nothing(self, db: Connection) -> None:
        assert claim_next_helper_job(db, CHAPTER_ID, NOW) is None

    def test_a_silent_claim_is_requeued_after_ten_minutes(self, db: Connection) -> None:
        (job,) = self._queued(db, 1)
        claim_next_helper_job(db, CHAPTER_ID, NOW)
        assert requeue_silent_helper_jobs(db, NOW + timedelta(minutes=9)) == 0
        assert requeue_silent_helper_jobs(db, NOW + timedelta(minutes=11)) == 1
        assert _scalar(db, "SELECT status::text FROM helper_jobs WHERE id=:i", i=job) == "queued"

    def test_a_live_helper_keeps_its_claim_by_heartbeat(self, db: Connection) -> None:
        (job,) = self._queued(db, 1)
        claim_next_helper_job(db, CHAPTER_ID, NOW)
        db.execute(
            sa.text("UPDATE helper_jobs SET heartbeat_at = :h WHERE id=:i"),
            {"h": NOW + timedelta(minutes=8), "i": job},
        )
        assert requeue_silent_helper_jobs(db, NOW + timedelta(minutes=12)) == 0

    def test_a_job_out_of_attempts_fails_instead_of_looping(self, db: Connection) -> None:
        (job,) = self._queued(db, 1)
        for _ in range(3):
            claim_next_helper_job(db, CHAPTER_ID, NOW)
            requeue_silent_helper_jobs(db, NOW + timedelta(minutes=11))
        assert _scalar(db, "SELECT status::text FROM helper_jobs WHERE id=:i", i=job) == "failed"
        assert claim_next_helper_job(db, CHAPTER_ID, NOW) is None

    def test_a_tick_requeues_and_reports_the_count(self, db: Connection) -> None:
        self._queued(db, 1)
        claim_next_helper_job(db, CHAPTER_ID, NOW)
        assert run_tick(db, NOW + timedelta(minutes=11)).helper_jobs_requeued == 1
        assert run_tick(db, NOW + timedelta(minutes=11)).helper_jobs_requeued == 0


def test_the_default_checklist_has_ten_items_in_order(db: Connection) -> None:
    rows = (
        db.execute(
            sa.text(
                "SELECT label FROM checklist_template_items "
                "WHERE template_id = '00000000-0000-0000-0000-0000000000c1' ORDER BY position"
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 10
    assert rows[0] == "Mentor confirmed and briefed"
    assert rows[-1] == "Attendance method ready"
