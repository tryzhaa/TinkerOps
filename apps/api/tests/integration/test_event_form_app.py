"""The create-event form against a real database, through the real app.

These tests commit (the app opens its own transactions), so each cleans up the
rows it made. The caller is a real allowlisted lead or a non-lead.
"""

import uuid
from datetime import UTC, datetime

import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from tests.conftest import TEST_EMAIL_DOMAIN
from tests.integration.conftest import FORM, cookie


def test_a_lead_creates_an_event_and_sees_its_stages(
    client: TestClient, people: dict[str, tuple[str, str]], engine: Engine
) -> None:
    client.cookies.update(cookie(people["lead"]))
    created = client.post("/events", data=FORM)
    assert created.status_code == 303
    page = client.get(created.headers["location"])
    assert page.status_code == 200
    assert "Git study jam" in page.text and "Lab 2" in page.text
    assert "Thursday 15 January 2099, 15:00 (Asia/Kolkata)" in page.text
    assert "Institutional approval (current)" in page.text
    assert "Event day" in page.text  # all stages are listed, not only the current one

    with engine.connect() as connection:
        event = connection.execute(
            sa.text(
                "SELECT stage, status::text AS status, brief_version, length(trace_id) AS n, "
                "starts_at FROM events WHERE title = 'Git study jam'"
            )
        ).one()
        history = connection.execute(
            sa.text("SELECT count(*) FROM event_brief_history WHERE version = 1")
        ).scalar_one()
    assert (event.stage, event.status, event.brief_version) == (0, "draft", 1)
    assert event.n == 32  # a root trace id is set at creation
    assert event.starts_at == datetime(2099, 1, 15, 9, 30, tzinfo=UTC)  # 15:00 Kolkata
    assert history >= 1


def test_the_new_event_appears_in_the_list(
    client: TestClient, people: dict[str, tuple[str, str]]
) -> None:
    client.cookies.update(cookie(people["lead"]))
    client.post("/events", data=FORM)
    assert "Git study jam" in client.get("/events").text


def test_a_bad_form_is_shown_again_with_every_problem_and_saves_nothing(
    client: TestClient, people: dict[str, tuple[str, str]], engine: Engine
) -> None:
    client.cookies.update(cookie(people["lead"]))
    response = client.post("/events", data={**FORM, "venue": "", "mentor": "", "budget": "x"})
    assert response.status_code == 422
    assert "An offline event needs a venue." in response.text
    assert "Name the mentor." in response.text
    assert 'value="Git study jam"' in response.text  # what they typed is kept
    with engine.connect() as connection:
        assert (
            connection.execute(
                sa.text("SELECT count(*) FROM events WHERE title = 'Git study jam'")
            ).scalar_one()
            == 0
        )


def test_text_typed_into_the_form_is_escaped_on_the_page(
    client: TestClient, people: dict[str, tuple[str, str]]
) -> None:
    client.cookies.update(cookie(people["lead"]))
    title = '<script>alert("x")</script>'
    response = client.post("/events", data={**FORM, "title": title, "venue": ""})
    assert "<script>alert" not in response.text
    assert "&lt;script&gt;" in response.text


def test_a_volunteer_cannot_create_an_event(
    client: TestClient, people: dict[str, tuple[str, str]], engine: Engine
) -> None:
    client.cookies.update(cookie(people["volunteer"]))
    assert client.post("/events", data=FORM).status_code == 403
    with engine.connect() as connection:
        assert (
            connection.execute(
                sa.text("SELECT count(*) FROM events WHERE title = 'Git study jam'")
            ).scalar_one()
            == 0
        )


def test_someone_not_on_the_allowlist_is_refused(client: TestClient) -> None:
    stranger = (str(uuid.uuid4()), f"stranger@{TEST_EMAIL_DOMAIN}")
    client.cookies.update(cookie(stranger))
    assert client.get("/events").status_code == 403


def test_an_unknown_event_is_a_404(client: TestClient, people: dict[str, tuple[str, str]]) -> None:
    client.cookies.update(cookie(people["lead"]))
    assert client.get(f"/events/{uuid.uuid4()}").status_code == 404
