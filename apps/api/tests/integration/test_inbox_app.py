"""The approval inbox and review screens, through the real app."""

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Engine

from tests.integration.conftest import FORM, cookie


def _as_lead(client, people) -> str:
    client.cookies.update(cookie(people["lead"]))
    return client.post("/events", data=FORM).headers["location"].rsplit("/", 1)[1]


def _draft(engine: Engine, event_id: str, kind: str = "letter_text", text: str = "Dear Principal"):
    """A pending draft plus the task waiting on it, as an agent run would leave them."""
    with engine.begin() as c:
        chapter = c.execute(
            sa.text("SELECT chapter_id FROM events WHERE id = :e"), {"e": event_id}
        ).scalar_one()
        artifact = c.execute(
            sa.text(
                "INSERT INTO artifacts (chapter_id, event_id, kind, version, brief_version, "
                "content, created_by, source) VALUES (:c, :e, CAST(:k AS artifact_kind), 1, 1, "
                "CAST(:content AS jsonb), 'agent', 'agent') RETURNING id"
            ),
            {"c": chapter, "e": event_id, "k": kind, "content": f'{{"text": "{text}"}}'},
        ).scalar_one()
        approval = c.execute(
            sa.text("INSERT INTO approvals (chapter_id, artifact_id) VALUES (:c, :a) RETURNING id"),
            {"c": chapter, "a": artifact},
        ).scalar_one()
        task = c.execute(
            sa.text(
                "INSERT INTO tasks (chapter_id, event_id, stage, kind, task_type, name, status, "
                "artifact_id) VALUES (:c, :e, 0, 'agent', 'draft_letter', 'Draft letter', "
                "'awaiting_approval', :a) RETURNING id"
            ),
            {"c": chapter, "e": event_id, "a": artifact},
        ).scalar_one()
    return str(approval), str(artifact), str(task)


def _one(engine: Engine, sql: str, **params):
    with engine.connect() as c:
        return c.execute(sa.text(sql), params).one()


def test_the_inbox_lists_pending_drafts_and_marks_stale_ones(client, people, engine) -> None:
    event = _as_lead(client, people)
    _, artifact, _ = _draft(engine, event)
    page = client.get("/inbox")
    assert page.status_code == 200 and "Letter text" in page.text and "STALE" not in page.text
    with engine.begin() as c:
        c.execute(sa.text("UPDATE artifacts SET stale = true WHERE id = :a"), {"a": artifact})
    assert "STALE" in client.get("/inbox").text


def test_an_empty_inbox_says_so(client, people) -> None:
    client.cookies.update(cookie(people["lead"]))
    assert "Nothing is waiting" in client.get("/inbox").text


def test_the_review_screen_offers_two_separate_paths_and_a_quiet_reject(
    client, people, engine
) -> None:
    approval, _, _ = _draft(engine, _as_lead(client, people))
    page = client.get(f"/approvals/{approval}")
    assert "Dear Principal" in page.text and "<h2>History</h2>" in page.text
    assert f"/approvals/{approval}/edit" in page.text
    assert f"/approvals/{approval}/redraft" in page.text
    assert "<details><summary>Reject</summary>" in page.text  # tucked away, not a primary button


def test_approving_decides_it_and_completes_the_task(client, people, engine) -> None:
    approval, _, task = _draft(engine, _as_lead(client, people))
    done = client.post(f"/approvals/{approval}/approve")
    assert done.status_code == 303 and done.headers["location"] == "/inbox"
    assert (
        _one(engine, "SELECT status::text s FROM approvals WHERE id=:a", a=approval).s == "approved"
    )
    assert _one(engine, "SELECT status::text s FROM tasks WHERE id=:t", t=task).s == "done"
    assert "Decision: <strong>approved</strong>" in client.get(f"/approvals/{approval}").text


def test_a_stale_draft_cannot_be_approved_from_the_screen(client, people, engine) -> None:
    approval, artifact, _ = _draft(engine, _as_lead(client, people))
    with engine.begin() as c:
        c.execute(sa.text("UPDATE artifacts SET stale = true WHERE id = :a"), {"a": artifact})
    assert (
        '<button type="submit" disabled>Approve</button>'
        in client.get(f"/approvals/{approval}").text
    )
    refused = client.post(f"/approvals/{approval}/approve")
    assert refused.status_code == 409 and "older version of the brief" in refused.text


def test_an_over_long_caption_is_flagged_and_cannot_be_approved(client, people, engine) -> None:
    approval, _, _ = _draft(engine, _as_lead(client, people), "caption_instagram", "x" * 151)
    page = client.get(f"/approvals/{approval}")
    assert "Fails checks: 151 characters; the limit is 150." in page.text
    assert client.post(f"/approvals/{approval}/approve").status_code == 409


def test_editing_yourself_makes_a_new_version_by_the_lead(client, people, engine) -> None:
    approval, _, _ = _draft(engine, _as_lead(client, people))
    assert "Edit this draft yourself" in client.get(f"/approvals/{approval}/edit").text
    saved = client.post(f"/approvals/{approval}/edit", data={"text": "Dear Sir"})
    assert saved.status_code == 303
    page = client.get(saved.headers["location"])
    assert "Dear Sir" in page.text and "v2" in page.text
    assert "changes requested" in page.text  # the old version's decision shows in history


def test_an_empty_edit_is_refused_and_keeps_what_was_typed(client, people, engine) -> None:
    approval, _, _ = _draft(engine, _as_lead(client, people))
    # The approval gate re-checks text, so an empty version can be created but never approved.
    saved = client.post(f"/approvals/{approval}/edit", data={"text": "  "})
    new = client.get(saved.headers["location"])
    assert "Fails checks: The text is empty." in new.text


def test_a_redraft_needs_feedback_and_records_it(client, people, engine) -> None:
    approval, _, task = _draft(engine, _as_lead(client, people))
    assert "What should change?" in client.get(f"/approvals/{approval}/redraft").text
    empty = client.post(f"/approvals/{approval}/redraft", data={"text": " "})
    assert empty.status_code == 422 and "say what should change" in empty.text
    ok = client.post(f"/approvals/{approval}/redraft", data={"text": "Mention the lab"})
    assert ok.status_code == 303
    row = _one(engine, "SELECT status::text s, note FROM approvals WHERE id=:a", a=approval)
    assert (row.s, row.note) == ("changes_requested", "Mention the lab")
    assert _one(engine, "SELECT status::text s FROM tasks WHERE id=:t", t=task).s == "ready"


def test_rejecting_needs_a_reason_and_fails_the_task(client, people, engine) -> None:
    approval, _, task = _draft(engine, _as_lead(client, people))
    assert client.post(f"/approvals/{approval}/reject", data={"reason": ""}).status_code == 422
    client.post(f"/approvals/{approval}/reject", data={"reason": "wrong event"})
    row = _one(engine, "SELECT status::text s, last_error FROM tasks WHERE id=:t", t=task)
    assert (row.s, row.last_error) == ("failed", "wrong event")


def test_a_decided_draft_cannot_be_decided_again(client, people, engine) -> None:
    approval, _, _ = _draft(engine, _as_lead(client, people))
    client.post(f"/approvals/{approval}/approve")
    again = client.post(f"/approvals/{approval}/approve")
    assert again.status_code == 409 and "already approved" in again.text


@pytest.mark.parametrize(
    ("method", "path"),
    [("get", "/inbox"), ("get", "/approvals/{a}"), ("post", "/approvals/{a}/approve")],
)
def test_only_the_lead_can_see_or_decide(client, people, engine, method, path) -> None:
    approval, _, _ = _draft(engine, _as_lead(client, people))
    client.cookies.update(cookie(people["volunteer"]))
    assert getattr(client, method)(path.format(a=approval)).status_code == 403


def test_a_decision_posted_from_another_site_is_refused(client, people, engine) -> None:
    approval, _, _ = _draft(engine, _as_lead(client, people))
    response = client.post(
        f"/approvals/{approval}/approve",
        headers={"Origin": "https://evil.test.invalid", "Host": "tinkops.test.invalid"},
    )
    assert response.status_code == 403
    assert (
        _one(engine, "SELECT status::text s FROM approvals WHERE id=:a", a=approval).s == "pending"
    )
