"""The Stage 0 letter end to end: draft, approve, hand to the helper, review the PDF."""

from pathlib import Path

import pytest
import sqlalchemy as sa

from routes.helper_api import get_storage
from tests.integration.conftest import FORM, cookie
from workflow.storage import LocalStorage

TOKEN = "helper-token-for-tests"
HEADERS = {"Authorization": f"Bearer {TOKEN}", "X-Helper-Version": "1.0.0"}


@pytest.fixture
def helper_env(client, monkeypatch, tmp_path):
    from main import app

    monkeypatch.setenv("HELPER_TOKEN", TOKEN)
    monkeypatch.setenv("HELPER_CHAPTER_ID", "00000000-0000-0000-0000-000000000001")
    storage = LocalStorage(Path(tmp_path))
    app.dependency_overrides[get_storage] = lambda: storage
    yield storage
    app.dependency_overrides.pop(get_storage, None)


def _create(client, people, **extra) -> str:
    client.cookies.update(cookie(people["lead"]))
    reply = client.post("/events", data={**FORM, **extra})
    return reply.headers["location"].rsplit("/", 1)[1]


def _approve_next(client, event: str, engine) -> str:
    with engine.connect() as c:
        approval = c.execute(
            sa.text(
                "SELECT p.id FROM approvals p JOIN artifacts a ON a.id = p.artifact_id "
                "WHERE a.event_id = :e AND p.status = 'pending' ORDER BY a.created_at LIMIT 1"
            ),
            {"e": event},
        ).scalar_one()
    assert client.post(f"/approvals/{approval}/approve").status_code == 303
    return str(approval)


def _tasks(engine, event: str) -> dict[str, str]:
    with engine.connect() as c:
        return {
            r.task_type: r.status
            for r in c.execute(
                sa.text("SELECT task_type, status::text status FROM tasks WHERE event_id = :e"),
                {"e": event},
            )
        }


def _letter_text(engine, event: str) -> str:
    with engine.connect() as c:
        return c.execute(
            sa.text(
                "SELECT content->>'text' FROM artifacts WHERE event_id = :e "
                "AND kind = 'letter_text' ORDER BY version DESC LIMIT 1"
            ),
            {"e": event},
        ).scalar_one()


def test_the_base_letter_is_drafted_without_any_ai(client, people, engine) -> None:
    event = _create(client, people)
    _approve_next(client, event, engine)  # the plan
    assert _tasks(engine, event)["draft_letter"] == "awaiting_approval"
    text = _letter_text(engine, event)
    assert "Git study jam" in text and "Arjun" in text and "Lab 2" in text
    assert "Respected Sir/Madam" in text


def test_extra_details_in_a_dry_run_are_woven_in_by_the_fixture_provider(
    client, people, engine
) -> None:
    event = _create(client, people, description="Bring laptops.", dry_run="1")
    _approve_next(client, event, engine)
    assert "Bring laptops." in _letter_text(engine, event)
    with engine.connect() as c:
        ai = c.execute(
            sa.text(
                "SELECT content->>'ai' FROM artifacts WHERE event_id = :e AND kind = 'letter_text'"
            ),
            {"e": event},
        ).scalar_one()
    assert ai == "true"


def test_extra_details_without_any_provider_are_used_verbatim(client, people, engine) -> None:
    event = _create(client, people, description="Please keep Lab 2 open till 6.")
    _approve_next(client, event, engine)
    assert "Please keep Lab 2 open till 6." in _letter_text(engine, event)


def test_approving_the_letter_queues_a_render_for_the_helper(client, people, engine) -> None:
    event = _create(client, people)
    _approve_next(client, event, engine)
    _approve_next(client, event, engine)
    assert _tasks(engine, event)["render_letter"] == "blocked_on_helper"
    with engine.connect() as c:
        job = c.execute(
            sa.text("SELECT kind::text k, status::text s, payload FROM helper_jobs")
        ).one()
    assert (job.k, job.s) == ("render_letter", "queued")
    assert "Respected Sir/Madam" in job.payload["html"] and job.payload["trace_id"]


def test_the_helper_claims_renders_and_the_pdf_awaits_approval(
    client, people, engine, helper_env
) -> None:
    event = _create(client, people)
    _approve_next(client, event, engine)
    _approve_next(client, event, engine)
    claimed = client.post("/helper/claim", headers=HEADERS).json()["job"]
    assert claimed["kind"] == "render_letter"
    assert _tasks(engine, event)["render_letter"] == "running"
    done = client.post(f"/helper/jobs/{claimed['id']}/result", headers=HEADERS, content=b"%PDF-1")
    assert done.status_code == 200
    assert _tasks(engine, event)["render_letter"] == "awaiting_approval"
    with engine.connect() as c:
        path = c.execute(
            sa.text("SELECT storage_path FROM artifacts WHERE kind = 'letter_pdf'")
        ).scalar_one()
    assert helper_env.get(path) == b"%PDF-1"
    assert client.post("/helper/claim", headers=HEADERS).json() == {"job": None}


def test_a_failed_render_is_retried_then_fails_the_task(client, people, engine, helper_env) -> None:
    event = _create(client, people)
    _approve_next(client, event, engine)
    _approve_next(client, event, engine)
    for attempt in range(3):
        job = client.post("/helper/claim", headers=HEADERS).json()["job"]
        assert job is not None
        outcome = client.post(
            f"/helper/jobs/{job['id']}/fail", headers=HEADERS, json={"error": "browser crashed"}
        ).json()["outcome"]
        assert outcome == ("retry" if attempt < 2 else "failed")
        expected = "blocked_on_helper" if attempt < 2 else "failed"
        assert _tasks(engine, event)["render_letter"] == expected


def test_the_helper_endpoints_refuse_bad_credentials_and_old_versions(
    client, monkeypatch, helper_env
) -> None:
    assert client.post("/helper/claim", headers={"X-Helper-Version": "1.0.0"}).status_code == 401
    bad = {"Authorization": "Bearer nope", "X-Helper-Version": "1.0.0"}
    assert client.post("/helper/claim", headers=bad).status_code == 401
    old = {**HEADERS, "X-Helper-Version": "0.9.0"}
    assert client.post("/helper/claim", headers=old).status_code == 426
    monkeypatch.delenv("HELPER_TOKEN")
    assert client.post("/helper/claim", headers=HEADERS).status_code == 503


def test_the_heartbeat_marks_the_helper_online(client, engine, helper_env) -> None:
    from datetime import UTC, datetime

    from workflow import helper_service

    assert client.post("/helper/heartbeat", headers=HEADERS).json() == {"status": "ok"}
    with engine.connect() as c:
        state = helper_service.status(
            c, __import__("uuid").UUID("00000000-0000-0000-0000-000000000001"), datetime.now(UTC)
        )
    assert state.state == "online"


def test_the_event_page_says_the_helper_is_needed_and_then_online(
    client, people, engine, helper_env
) -> None:
    event = _create(client, people)
    _approve_next(client, event, engine)
    _approve_next(client, event, engine)
    page = client.get(f"/events/{event}").text
    assert "Waiting for the helper (1)" in page
    client.post("/helper/heartbeat", headers=HEADERS)
    assert "helper is online" in client.get(f"/events/{event}").text


def test_the_real_helper_renders_the_letter_through_the_api(
    client, people, engine, helper_env
) -> None:
    from helper.client import HelperClient
    from helper.main import work_once

    event = _create(client, people)
    _approve_next(client, event, engine)
    _approve_next(client, event, engine)
    # The test client is an httpx client, so the helper talks to the app with no network.
    helper = HelperClient("http://testserver", TOKEN, http=client)
    assert work_once(helper)
    assert _tasks(engine, event)["render_letter"] == "awaiting_approval"
    with engine.connect() as c:
        path = c.execute(
            sa.text("SELECT storage_path FROM artifacts WHERE kind = 'letter_pdf'")
        ).scalar_one()
    assert helper_env.get(path).startswith(b"%PDF")


def test_a_silent_helper_is_requeued_then_failed_and_the_task_follows(
    client, people, engine, helper_env
) -> None:
    from datetime import UTC, datetime, timedelta

    from workflow.helper_service import reconcile
    from workflow.jobs import requeue_silent_helper_jobs

    event = _create(client, people)
    _approve_next(client, event, engine)
    _approve_next(client, event, engine)
    later = datetime.now(UTC) + timedelta(hours=1)
    for attempt in range(3):
        assert client.post("/helper/claim", headers=HEADERS).json()["job"] is not None
        with engine.begin() as c:
            assert requeue_silent_helper_jobs(c, later) == 1
            reconcile(c)
        expected = "blocked_on_helper" if attempt < 2 else "failed"
        assert _tasks(engine, event)["render_letter"] == expected
