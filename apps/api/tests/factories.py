"""Per-test row factories. Each test states its own preconditions (docs/testing-strategy.md)."""

import uuid
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from sqlalchemy.engine import Connection

CHAPTER_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")


def make_event(
    connection: Connection,
    *,
    chapter_id: uuid.UUID = CHAPTER_ID,
    mode: str = "offline",
    trace_id: str | None = None,
) -> uuid.UUID:
    event_id = uuid.uuid4()
    offline = mode == "offline"
    connection.execute(
        sa.text("""
            INSERT INTO events (id, chapter_id, title, event_type, starts_at, mode, venue_text,
                                online_link, mentor_text, target_departments, target_years,
                                budget_amount, trace_id)
            VALUES (:id, :c, 'Git study jam', 'study_jam', :starts, CAST(:mode AS event_mode),
                    :venue, :link, 'Arjun', ARRAY['CSE'], ARRAY['2'], 1500, :trace)
            """),
        {
            "id": event_id,
            "c": chapter_id,
            "starts": datetime.now(UTC) + timedelta(days=7),
            "mode": mode,
            "venue": "Lab 2" if offline else None,
            "link": None if offline else "https://meet.test.invalid/abc",
            "trace": trace_id or uuid.uuid4().hex,
        },
    )
    return event_id


def make_artifact(
    connection: Connection,
    event_id: uuid.UUID,
    *,
    kind: str = "letter_text",
    version: int = 1,
    content: str = '{"text": "draft"}',
) -> uuid.UUID:
    return connection.execute(
        sa.text("""
            INSERT INTO artifacts (chapter_id, event_id, kind, version, brief_version, content,
                                   created_by, source)
            VALUES (:c, :e, CAST(:k AS artifact_kind), :v, 1, CAST(:content AS jsonb),
                    'agent', 'agent')
            RETURNING id
            """),
        {"c": CHAPTER_ID, "e": event_id, "k": kind, "v": version, "content": content},
    ).scalar_one()


def make_task(
    connection: Connection,
    event_id: uuid.UUID,
    *,
    task_type: str = "draft_letter",
    status: str = "pending",
) -> uuid.UUID:
    return connection.execute(
        sa.text("""
            INSERT INTO tasks (chapter_id, event_id, stage, kind, task_type, name, status)
            VALUES (:c, :e, 0, 'agent', :t, :t, CAST(:s AS task_status))
            RETURNING id
            """),
        {"c": CHAPTER_ID, "e": event_id, "t": task_type, "s": status},
    ).scalar_one()


def make_helper_job(
    connection: Connection,
    task_id: uuid.UUID,
    *,
    status: str = "queued",
    created_offset: timedelta = timedelta(0),
) -> uuid.UUID:
    return connection.execute(
        sa.text("""
            INSERT INTO helper_jobs (chapter_id, task_id, kind, status, created_at)
            VALUES (:c, :t, 'render_letter', CAST(:s AS helper_job_status), now() + :off)
            RETURNING id
            """),
        {"c": CHAPTER_ID, "t": task_id, "s": status, "off": created_offset},
    ).scalar_one()
