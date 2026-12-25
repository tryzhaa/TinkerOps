"""Editing a brief through the real app, including the stale-artifact flow."""

import uuid
from collections.abc import Iterator

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from tests.integration.conftest import FORM, cookie


def _create(client: TestClient, people: dict[str, tuple[str, str]]) -> str:
    client.cookies.update(cookie(people["lead"]))
    return client.post("/events", data=FORM).headers["location"].rsplit("/", 1)[1]


def _edit_data(event_id: str, version: int = 1, **over: str) -> dict[str, str]:
    return {**FORM, **over, "expected_version": str(version)}


@pytest.fixture
def built(client, people, engine: Engine) -> Iterator[dict]:
    """An event with an approved letter, a done task and a published caption."""
    event_id = _create(client, people)
    with engine.begin() as c:
        chapter = c.execute(
            sa.text("SELECT chapter_id FROM events WHERE id = :e"), {"e": event_id}
        ).scalar_one()
        lead = c.execute(
            sa.text("SELECT user_id FROM profiles WHERE email = :m"), {"m": people["lead"][1]}
        ).scalar_one()
        ids = {}
        for kind in ("letter_text", "caption_instagram"):
            ids[kind] = c.execute(
                sa.text(
                    "INSERT INTO artifacts (chapter_id, event_id, kind, version, brief_version, "
                    "created_by, source, published_at) VALUES (:c, :e, CAST(:k AS artifact_kind), "
                    "1, 1, 'agent', 'agent', CASE WHEN :k = 'caption_instagram' THEN now() END) "
                    "RETURNING id"
                ),
                {"c": chapter, "e": event_id, "k": kind},
            ).scalar_one()
            c.execute(
                sa.text(
                    "INSERT INTO approvals (chapter_id, artifact_id, status, decided_by, "
                    "decided_at) VALUES (:c, :a, 'approved', :u, now())"
                ),
                {"c": chapter, "a": ids[kind], "u": lead},
            )
        task = c.execute(
            sa.text(
                "INSERT INTO tasks (chapter_id, event_id, stage, kind, task_type, name, status, "
                "artifact_id) VALUES (:c, :e, 0, 'agent', 'draft_letter', 'Draft letter', "
                "'done', :a) RETURNING id"
            ),
            {"c": chapter, "e": event_id, "a": ids["letter_text"]},
        ).scalar_one()
    return {"event": event_id, "artifacts": ids, "task": task}


def _row(engine: Engine, sql: str, **params: object) -> sa.Row:
    with engine.connect() as c:
        return c.execute(sa.text(sql), params).one()


def test_the_edit_form_is_filled_in_for_the_lead(client, people) -> None:
    event_id = _create(client, people)
    page = client.get(f"/events/{event_id}/edit")
    assert page.status_code == 200
    assert 'value="Git study jam"' in page.text and 'value="15:00"' in page.text
    assert 'name="expected_version" value="1"' in page.text


def test_only_the_lead_can_open_or_save_an_edit(client, people) -> None:
    event_id = _create(client, people)
    client.cookies.update(cookie(people["volunteer"]))
    assert client.get(f"/events/{event_id}/edit").status_code == 403
    assert client.post(f"/events/{event_id}/edit", data=_edit_data(event_id)).status_code == 403


def test_an_edit_with_nothing_built_yet_saves_straight_away(client, people, engine) -> None:
    event_id = _create(client, people)
    done = client.post(f"/events/{event_id}/edit", data=_edit_data(event_id, mentor="Meera"))
    assert done.status_code == 303
    event = _row(engine, "SELECT mentor_text, brief_version FROM events WHERE id=:e", e=event_id)
    assert (event.mentor_text, event.brief_version) == ("Meera", 2)
    history = _row(
        engine,
        "SELECT source, changes FROM event_brief_history WHERE event_id=:e AND version=2",
        e=event_id,
    )
    assert history.source == "edit"
    assert history.changes == {"mentor_text": {"from": "Arjun", "to": "Meera"}}
    audit = _row(
        engine,
        "SELECT details FROM audit_log WHERE entity_id=:e AND action='brief.edit'",
        e=event_id,
    )
    assert audit.details["fields"] == ["mentor_text"]
    assert "Meera" not in str(audit.details)  # names stay out of the audit log


def test_saving_with_no_change_does_not_bump_the_version(client, people, engine) -> None:
    event_id = _create(client, people)
    assert client.post(f"/events/{event_id}/edit", data=_edit_data(event_id)).status_code == 303
    assert _row(engine, "SELECT brief_version v FROM events WHERE id=:e", e=event_id).v == 1


def test_the_confirmation_names_what_will_be_undone_and_changes_nothing(
    client, built, engine
) -> None:
    event_id = built["event"]
    page = client.post(f"/events/{event_id}/edit", data=_edit_data(event_id, start_time="16:00"))
    assert page.status_code == 200
    assert "Change the start time?" in page.text
    assert "void approvals: 2" in page.text and "letter_text" in page.text
    assert "reopen tasks: 1" in page.text and "Draft letter" in page.text
    assert "already published and cannot be recalled" in page.text
    assert "caption_instagram" in page.text and "Change anyway" in page.text
    # Nothing was saved yet.
    assert _row(engine, "SELECT brief_version v FROM events WHERE id=:e", e=event_id).v == 1
    assert _row(engine, "SELECT count(*) n FROM approvals WHERE status='approved'").n >= 2


def test_confirming_voids_approvals_marks_stale_and_reopens_tasks(client, built, engine) -> None:
    event_id = built["event"]
    done = client.post(
        f"/events/{event_id}/edit",
        data={**_edit_data(event_id, start_time="16:00"), "confirm": "1"},
    )
    assert done.status_code == 303
    assert _row(engine, "SELECT brief_version v FROM events WHERE id=:e", e=event_id).v == 2
    for artifact in built["artifacts"].values():
        assert _row(engine, "SELECT stale s FROM artifacts WHERE id=:a", a=artifact).s is True
        approval = _row(
            engine, "SELECT status::text s FROM approvals WHERE artifact_id=:a", a=artifact
        )
        assert approval.s == "voided"
    assert (
        _row(engine, "SELECT status::text s FROM tasks WHERE id=:t", t=built["task"]).s == "pending"
    )


def test_a_stale_form_is_refused_with_a_409(client, people) -> None:
    event_id = _create(client, people)
    client.post(f"/events/{event_id}/edit", data=_edit_data(event_id, mentor="Meera"))
    again = client.post(f"/events/{event_id}/edit", data=_edit_data(event_id, mentor="Zed"))
    assert again.status_code == 409


def test_a_bad_edit_is_shown_again_and_saves_nothing(client, people, engine) -> None:
    event_id = _create(client, people)
    bad = client.post(f"/events/{event_id}/edit", data=_edit_data(event_id, budget="x", mentor=""))
    assert bad.status_code == 422 and "Name the mentor." in bad.text
    assert _row(engine, "SELECT brief_version v FROM events WHERE id=:e", e=event_id).v == 1


def test_an_edit_from_another_site_is_refused(client, people) -> None:
    event_id = _create(client, people)
    response = client.post(
        f"/events/{event_id}/edit",
        data=_edit_data(event_id),
        headers={"Origin": "https://evil.test.invalid", "Host": "tinkops.test.invalid"},
    )
    assert response.status_code == 403


def test_an_unknown_event_is_a_404(client, people) -> None:
    client.cookies.update(cookie(people["lead"]))
    assert client.get(f"/events/{uuid.uuid4()}/edit").status_code == 404
