"""Row-level security for the month-one tables (migration 0002).

Negative cases first: what core and volunteer cannot see or do. Every query runs
as `authenticated` through `acting_as`; the owner connection is used only to set
up rows, never to assert on them.
"""

import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError

from common.constants import Role
from tests.conftest import CHAPTER_ID, acting_as, make_chapter, make_profile
from tests.factories import make_artifact, make_event, make_task

pytestmark = [pytest.mark.integration, pytest.mark.rls]

STUDENT_TABLES = ["students", "registrations", "attendance", "feedback_responses"]
LEAD_ONLY_TABLES = [*STUDENT_TABLES, "audit_log", "helper_jobs"]


def _count(connection: Connection, table: str) -> int:
    return connection.execute(sa.text(f"SELECT count(*) FROM {table}")).scalar_one()


def _seed_student_row(db: Connection, event_id: uuid.UUID) -> None:
    student_id = uuid.uuid4()
    db.execute(
        sa.text("INSERT INTO students (id, chapter_id, email) VALUES (:i, :c, :e)"),
        {"i": student_id, "c": CHAPTER_ID, "e": "student@test.invalid"},
    )
    db.execute(
        sa.text("INSERT INTO registrations (chapter_id, event_id, student_id) VALUES (:c, :e, :s)"),
        {"c": CHAPTER_ID, "e": event_id, "s": student_id},
    )
    db.execute(
        sa.text(
            "INSERT INTO attendance (chapter_id, event_id, student_id, checked_in_at) "
            "VALUES (:c, :e, :s, now())"
        ),
        {"c": CHAPTER_ID, "e": event_id, "s": student_id},
    )
    db.execute(
        sa.text(
            "INSERT INTO feedback_responses (chapter_id, event_id, student_id) VALUES (:c, :e, :s)"
        ),
        {"c": CHAPTER_ID, "e": event_id, "s": student_id},
    )


def _seed_lead_only_rows(db: Connection) -> None:
    event_id = make_event(db)
    _seed_student_row(db, event_id)
    db.execute(
        sa.text(
            "INSERT INTO audit_log (chapter_id, action, entity, entity_id) "
            "VALUES (:c, 'create', 'event', :e)"
        ),
        {"c": CHAPTER_ID, "e": event_id},
    )
    task_id = make_task(db, event_id)
    db.execute(
        sa.text(
            "INSERT INTO helper_jobs (chapter_id, task_id, kind) VALUES (:c, :t, 'render_letter')"
        ),
        {"c": CHAPTER_ID, "t": task_id},
    )


class TestLeadOnlyTables:
    @pytest.mark.parametrize("table", LEAD_ONLY_TABLES)
    @pytest.mark.parametrize("role", [Role.CORE, Role.VOLUNTEER])
    def test_core_and_volunteer_see_zero_rows(self, db: Connection, table: str, role: Role) -> None:
        _seed_lead_only_rows(db)
        assert _count(db, table) >= 1  # the rows exist; the owner connection proves it
        member = make_profile(db, role)
        with acting_as(db, member) as connection:
            assert _count(connection, table) == 0

    @pytest.mark.parametrize("table", LEAD_ONLY_TABLES)
    def test_the_lead_can_read_them(self, db: Connection, table: str) -> None:
        _seed_lead_only_rows(db)
        lead = make_profile(db, Role.LEAD)
        with acting_as(db, lead) as connection:
            assert _count(connection, table) >= 1

    @pytest.mark.parametrize("table", STUDENT_TABLES)
    def test_even_the_lead_cannot_write_student_data_through_a_user_path(
        self, db: Connection, table: str
    ) -> None:
        lead = make_profile(db, Role.LEAD)
        with acting_as(db, lead) as connection, pytest.raises(DBAPIError):
            connection.execute(sa.text(f"DELETE FROM {table}"))


class TestEvents:
    def test_volunteers_see_no_events(self, db: Connection) -> None:
        make_event(db)
        volunteer = make_profile(db, Role.VOLUNTEER)
        with acting_as(db, volunteer) as connection:
            assert _count(connection, "events") == 0

    def test_core_can_read_events_but_not_change_them(self, db: Connection) -> None:
        event_id = make_event(db)
        core = make_profile(db, Role.CORE)
        with acting_as(db, core) as connection:
            assert _count(connection, "events") == 1
            updated = connection.execute(
                sa.text("UPDATE events SET title = 'hijacked' WHERE id = :i"), {"i": event_id}
            )
            assert updated.rowcount == 0

    def test_core_cannot_create_events(self, db: Connection) -> None:
        core = make_profile(db, Role.CORE)
        with acting_as(db, core) as connection, pytest.raises(DBAPIError):
            make_event(connection)

    def test_the_lead_cannot_write_the_state_machines_columns(self, db: Connection) -> None:
        """stage, status, brief_version and trace_id belong to the state machine alone."""
        event_id = make_event(db)
        lead = make_profile(db, Role.LEAD)
        for column, value in (
            ("stage", "5"),
            ("status", "'completed'"),
            ("brief_version", "99"),
            ("trace_id", "'other'"),
            ("is_dry_run", "true"),
        ):
            with acting_as(db, lead) as connection, pytest.raises(DBAPIError):
                connection.execute(
                    sa.text(f"UPDATE events SET {column} = {value} WHERE id = :i"), {"i": event_id}
                )

    def test_the_lead_can_edit_the_brief(self, db: Connection) -> None:
        event_id = make_event(db)
        lead = make_profile(db, Role.LEAD)
        with acting_as(db, lead) as connection:
            updated = connection.execute(
                sa.text("UPDATE events SET title = 'New title' WHERE id = :i"), {"i": event_id}
            )
            assert updated.rowcount == 1

    def test_another_chapters_events_are_invisible(self, db: Connection) -> None:
        other = make_chapter(db)
        make_event(db, chapter_id=other)
        lead = make_profile(db, Role.LEAD)
        with acting_as(db, lead) as connection:
            assert _count(connection, "events") == 0


class TestArtifactsApprovalsTasks:
    def test_volunteers_see_none_of_them(self, db: Connection) -> None:
        event_id = make_event(db)
        make_artifact(db, event_id)
        make_task(db, event_id)
        volunteer = make_profile(db, Role.VOLUNTEER)
        with acting_as(db, volunteer) as connection:
            for table in ("artifacts", "approvals", "tasks"):
                assert _count(connection, table) == 0

    def test_core_cannot_approve(self, db: Connection) -> None:
        event_id = make_event(db)
        artifact_id = make_artifact(db, event_id)
        approval_id = db.execute(
            sa.text("INSERT INTO approvals (chapter_id, artifact_id) VALUES (:c, :a) RETURNING id"),
            {"c": CHAPTER_ID, "a": artifact_id},
        ).scalar_one()
        core = make_profile(db, Role.CORE)
        with acting_as(db, core) as connection:
            result = connection.execute(
                sa.text(
                    "UPDATE approvals SET status = 'approved', decided_by = :u, decided_at = now() "
                    "WHERE id = :i"
                ),
                {"u": core, "i": approval_id},
            )
            assert result.rowcount == 0
        status = db.execute(
            sa.text("SELECT status::text FROM approvals WHERE id = :i"), {"i": approval_id}
        ).scalar_one()
        assert status == "pending"

    def test_core_can_add_a_draft_version_but_the_lead_alone_changes_a_row(
        self, db: Connection
    ) -> None:
        event_id = make_event(db)
        artifact_id = make_artifact(db, event_id)
        core = make_profile(db, Role.CORE)
        with acting_as(db, core) as connection:
            connection.execute(
                sa.text(
                    "INSERT INTO artifacts (chapter_id, event_id, kind, version, brief_version, "
                    "created_by, source, parent_artifact_id) "
                    "VALUES (:c, :e, 'letter_text', 2, 1, 'core', 'user', :p)"
                ),
                {"c": CHAPTER_ID, "e": event_id, "p": artifact_id},
            )
            result = connection.execute(
                sa.text("UPDATE artifacts SET stale = true WHERE id = :i"), {"i": artifact_id}
            )
            assert result.rowcount == 0

    def test_nobody_changes_task_status_through_a_user_path(self, db: Connection) -> None:
        event_id = make_event(db)
        task_id = make_task(db, event_id)
        lead = make_profile(db, Role.LEAD)
        with acting_as(db, lead) as connection, pytest.raises(DBAPIError):
            connection.execute(
                sa.text("UPDATE tasks SET status = 'done' WHERE id = :i"), {"i": task_id}
            )


class TestChecklistItems:
    def _item(self, db: Connection, event_id: uuid.UUID, owner: uuid.UUID | None) -> uuid.UUID:
        return db.execute(
            sa.text(
                "INSERT INTO checklist_items (chapter_id, event_id, label, owner_id) "
                "VALUES (:c, :e, 'Venue booked', :o) RETURNING id"
            ),
            {"c": CHAPTER_ID, "e": event_id, "o": owner},
        ).scalar_one()

    @pytest.mark.parametrize("role", [Role.CORE, Role.VOLUNTEER])
    def test_a_member_sees_only_the_items_they_own(self, db: Connection, role: Role) -> None:
        event_id = make_event(db)
        member = make_profile(db, role)
        someone_else = make_profile(db, Role.CORE)
        self._item(db, event_id, member)
        self._item(db, event_id, someone_else)
        self._item(db, event_id, None)
        with acting_as(db, member) as connection:
            assert _count(connection, "checklist_items") == 1

    @pytest.mark.parametrize("role", [Role.CORE, Role.VOLUNTEER])
    def test_a_member_can_tick_off_their_own_item(self, db: Connection, role: Role) -> None:
        event_id = make_event(db)
        member = make_profile(db, role)
        item = self._item(db, event_id, member)
        with acting_as(db, member) as connection:
            result = connection.execute(
                sa.text(
                    "UPDATE checklist_items SET done = true, done_at = now(), note = 'ok' "
                    "WHERE id = :i"
                ),
                {"i": item},
            )
            assert result.rowcount == 1

    @pytest.mark.parametrize("role", [Role.CORE, Role.VOLUNTEER])
    def test_a_member_cannot_reassign_or_reschedule_their_item(
        self, db: Connection, role: Role
    ) -> None:
        event_id = make_event(db)
        member = make_profile(db, role)
        other = make_profile(db, Role.VOLUNTEER)
        item = self._item(db, event_id, member)
        for assignment in ("owner_id = :o", "label = 'renamed'", "due_at = now()"):
            with acting_as(db, member) as connection, pytest.raises(DBAPIError):
                connection.execute(
                    sa.text(f"UPDATE checklist_items SET {assignment} WHERE id = :i"),
                    {"i": item, "o": other},
                )

    def test_a_member_cannot_tick_off_someone_elses_item(self, db: Connection) -> None:
        event_id = make_event(db)
        member = make_profile(db, Role.VOLUNTEER)
        owner = make_profile(db, Role.CORE)
        item = self._item(db, event_id, owner)
        with acting_as(db, member) as connection:
            result = connection.execute(
                sa.text("UPDATE checklist_items SET note = 'mine now' WHERE id = :i"), {"i": item}
            )
            assert result.rowcount == 0


def test_every_new_table_forces_rls(db: Connection) -> None:
    tables = [
        "mentors",
        "venues",
        "events",
        "event_brief_history",
        "artifacts",
        "approvals",
        "tasks",
        "helper_jobs",
        "helper_status",
        "checklist_templates",
        "checklist_template_items",
        "checklist_items",
        "audit_log",
        "students",
        "registrations",
        "attendance",
        "feedback_responses",
    ]
    rows = db.execute(
        sa.text(
            "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
            "WHERE relname = ANY(:t) AND relkind = 'r'"
        ),
        {"t": tables},
    ).all()
    assert {name for name, *_ in rows} == set(tables)
    for name, enabled, forced in rows:
        assert enabled, f"{name} has RLS disabled"
        assert forced, f"{name} does not force RLS on its owner"
