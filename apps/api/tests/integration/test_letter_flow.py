"""The Stage 0 letter end to end: draft, approve, hand to the helper, review the PDF."""

from uuid import uuid4

import pytest
import sqlalchemy as sa

from tests.integration.conftest import FORM, HEADERS, TOKEN, cookie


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


def _pending(engine, event: str) -> dict[str, str]:
    with engine.connect() as c:
        return {
            r.kind: str(r.id)
            for r in c.execute(
                sa.text(
                    "SELECT a.kind::text AS kind, p.id FROM approvals p "
                    "JOIN artifacts a ON a.id = p.artifact_id "
                    "WHERE a.event_id = :e AND p.status = 'pending'"
                ),
                {"e": event},
            )
        }


def _drain_helper(client, helper_env) -> int:
    from helper.client import HelperClient
    from helper.main import work_once

    helper = HelperClient("http://testserver", TOKEN, http=client)
    done = 0
    while work_once(helper):
        done += 1
    return done


def test_a_dry_run_event_goes_from_brief_to_everything_awaiting_the_lead(
    client, people, engine, helper_env
) -> None:
    event = _create(client, people, dry_run="1")
    _approve_next(client, event, engine)  # plan
    pending = _pending(engine, event)
    assert "letter_text" in pending
    client.post(f"/approvals/{pending['letter_text']}/approve")
    pending = _pending(engine, event)
    assert {"poster_brief", "caption_instagram", "message_whatsapp", "post_linkedin"} <= set(
        pending
    )
    for kind in ("caption_instagram", "message_whatsapp", "post_linkedin"):
        client.post(f"/approvals/{pending[kind]}/approve")
    client.post(f"/approvals/{pending['poster_brief']}/approve")
    tasks = _tasks(engine, event)
    assert tasks["render_letter"] == tasks["render_poster_feed"] == "blocked_on_helper"
    assert _drain_helper(client, helper_env) == 4
    pending = _pending(engine, event)
    assert {"letter_pdf", "poster_feed", "poster_story", "poster_whatsapp"} == set(pending) - {
        "portal_values"
    }
    for kind, approval in pending.items():
        if kind != "portal_values":
            client.post(f"/approvals/{approval}/approve")
    tasks = _tasks(engine, event)
    assert tasks["approve_promotion"] == "done" and tasks["render_poster_story"] == "done"
    # only the portal values wait: they are approved when the lead is at the portal
    assert set(_pending(engine, event)) == {"portal_values"}


def test_the_lead_can_look_at_a_rendered_poster_before_approving(
    client, people, engine, helper_env
) -> None:
    event = _create(client, people, dry_run="1")
    _approve_next(client, event, engine)
    client.post(f"/approvals/{_pending(engine, event)['letter_text']}/approve")
    client.post(f"/approvals/{_pending(engine, event)['poster_brief']}/approve")
    _drain_helper(client, helper_env)
    poster = _pending(engine, event)["poster_feed"]
    assert f"/approvals/{poster}/file" in client.get(f"/approvals/{poster}").text
    image = client.get(f"/approvals/{poster}/file")
    assert image.headers["content-type"] == "image/png" and image.content.startswith(b"\x89PNG")
    brief = _pending(engine, event).get("poster_brief")
    assert brief is None  # already approved above
    assert client.get(f"/approvals/{uuid4()}/file").status_code == 404


def test_without_a_provider_the_copy_and_poster_come_from_templates(client, people, engine) -> None:
    event = _create(client, people)
    _approve_next(client, event, engine)
    client.post(f"/approvals/{_pending(engine, event)['letter_text']}/approve")
    pending = _pending(engine, event)
    page = client.get(f"/approvals/{pending['caption_instagram']}").text
    assert "Git study jam" in page and "Approve" in page
    poster = client.get(f"/approvals/{pending['poster_brief']}").text
    assert "bold-band" in poster and "forest" in poster
    with engine.connect() as c:
        sources = {
            r.kind: r.source
            for r in c.execute(
                sa.text(
                    "SELECT kind::text AS kind, source::text AS source FROM artifacts "
                    "WHERE event_id = :e"
                ),
                {"e": event},
            )
        }
    assert sources["caption_instagram"] == "rule" and sources["poster_brief"] == "rule"


def _claim(client, kind: str) -> dict:
    """Claim jobs in queue order until one of this kind comes up."""
    while True:
        job = client.post("/helper/claim", headers=HEADERS).json()["job"]
        assert job is not None, f"no {kind} job was queued"
        if job["kind"] == kind:
            return job


def _get_to_portal_values(client, people, engine, helper_env) -> tuple[str, str]:
    """The portal waits for the poster (2026-12-29), so make and render the poster first."""
    event = _create(client, people)
    _approve_next(client, event, engine)
    client.post(f"/approvals/{_pending(engine, event)['letter_text']}/approve")
    assert "portal_values" not in _pending(engine, event)  # nothing filled yet
    assert _tasks(engine, event)["portal_fill"] == "pending"
    client.post(f"/approvals/{_pending(engine, event)['poster_brief']}/approve")
    assert _drain_helper(client, helper_env) >= 1  # the poster (and letter) are rendered
    assert "portal_values" not in _pending(engine, event)  # a rendered poster is not enough
    client.post(f"/approvals/{_pending(engine, event)['poster_feed']}/approve")
    values = _pending(engine, event)["portal_values"]
    return event, values


def test_the_portal_values_are_shown_for_approval_and_for_copying(
    client, people, engine, helper_env
) -> None:
    event, values = _get_to_portal_values(client, people, engine, helper_env)
    review = client.get(f"/approvals/{values}").text
    assert "Event title" in review and "Git study jam" in review and "2099-01-15" in review
    page = client.get(f"/events/{event}/portal").text
    assert "not been approved yet" in page and 'value="Lab 2"' in page
    assert "Register by hand" in client.get(f"/events/{event}").text


def test_an_approved_portal_job_that_matches_finishes_the_task(
    client, people, engine, helper_env
) -> None:
    event, values = _get_to_portal_values(client, people, engine, helper_env)
    client.post(f"/approvals/{values}/approve")
    assert _tasks(engine, event)["portal_readback"] == "blocked_on_helper"
    job = _claim(client, "portal_fill")
    # the job never carries an OTP, a cookie or a token
    assert set(job["payload"]) == {"trace_id", "event_id", "values"}
    assert client.post(f"/helper/jobs/{job['id']}/heartbeat", headers=HEADERS).status_code == 200
    outcome = client.post(
        f"/helper/jobs/{job['id']}/done", headers=HEADERS, json={"submitted": True, "differs": []}
    )
    assert outcome.json() == {"outcome": "done"}
    assert _tasks(engine, event)["portal_readback"] == "done"


@pytest.mark.parametrize(
    ("result", "reason"),
    [
        ({"submitted": True, "differs": ["venue"]}, "different values for: venue"),
        ({"submitted": False, "differs": []}, "not submitted"),
    ],
)
def test_a_mismatch_or_missing_submit_needs_the_lead(
    client, people, engine, helper_env, result, reason
) -> None:
    event, values = _get_to_portal_values(client, people, engine, helper_env)
    client.post(f"/approvals/{values}/approve")
    job = _claim(client, "portal_fill")
    client.post(f"/helper/jobs/{job['id']}/done", headers=HEADERS, json=result)
    assert _tasks(engine, event)["portal_readback"] == "needs_human"
    with engine.connect() as c:
        error = c.execute(
            sa.text(
                "SELECT last_error FROM tasks WHERE task_type = 'portal_readback' "
                "AND event_id = :e"
            ),
            {"e": event},
        ).scalar_one()
    assert reason in error


def test_the_lead_can_register_by_hand_and_the_waiting_job_is_dropped(
    client, people, engine, helper_env
) -> None:
    event, values = _get_to_portal_values(client, people, engine, helper_env)
    client.post(f"/approvals/{values}/approve")
    assert client.post(f"/events/{event}/portal/done").status_code == 303
    assert _tasks(engine, event)["portal_readback"] == "done"
    with engine.connect() as c:
        job = c.execute(
            sa.text("SELECT status::text, error FROM helper_jobs WHERE kind = 'portal_fill'")
        ).one()
    assert tuple(job) == ("failed", "done by hand")
    assert client.post(f"/events/{event}/portal/done").status_code == 409


def test_job_endpoints_for_an_unknown_job_are_404(client, helper_env) -> None:
    ghost = uuid4()
    for path, body in (
        ("heartbeat", {}),
        ("done", {"submitted": True}),
        ("fail", {"error": "x"}),
        ("result", None),
    ):
        reply = (
            client.post(f"/helper/jobs/{ghost}/{path}", headers=HEADERS, json=body)
            if body is not None
            else client.post(f"/helper/jobs/{ghost}/result", headers=HEADERS, content=b"x")
        )
        assert reply.status_code == 404
    assert (
        client.post(f"/helper/jobs/{ghost}/result", headers=HEADERS, content=b"").status_code == 400
    )
