"""The create-event form against a real database, through the real app.

These tests commit (the app opens its own transactions), so each cleans up the
rows it made. The caller is a real allowlisted lead or a non-lead.
"""

import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime

import jwt
import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from main import app
from sqlalchemy.engine import Engine

from common.constants import Role
from routes import db as routes_db
from tests.conftest import CHAPTER_ID, TEST_EMAIL_DOMAIN

SECRET = "integration-secret-" + "x" * 32

FORM = {
    "title": "Git study jam",
    "event_type": "study_jam",
    "mode": "offline",
    "date": "2099-01-15",
    "start_time": "15:00",
    "end_time": "17:00",
    "venue": "Lab 2",
    "mentor": "Arjun",
    "departments": "CSE, ECE",
    "years": "2",
    "budget": "1500",
}


@pytest.fixture
def client(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    url = engine.url.render_as_string(hide_password=False)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("SUPABASE_JWT_SECRET", SECRET)
    routes_db.engine.cache_clear()
    yield TestClient(app, follow_redirects=False)
    routes_db.engine.cache_clear()


@pytest.fixture
def people(engine: Engine) -> Iterator[dict[str, tuple[str, str]]]:
    """An allowlisted lead and an allowlisted volunteer, removed afterwards."""
    made: dict[str, tuple[str, str]] = {}
    with engine.begin() as connection:
        for role in (Role.LEAD, Role.VOLUNTEER):
            email = f"{role.value}-{uuid.uuid4().hex[:8]}@{TEST_EMAIL_DOMAIN}"
            connection.execute(
                sa.text("INSERT INTO allowlist (email, chapter_id, role) VALUES (:e, :c, :r)"),
                {"e": email, "c": CHAPTER_ID, "r": role.value},
            )
            made[role.value] = (str(uuid.uuid4()), email)
    yield made
    with engine.begin() as connection:
        emails = [email for _, email in made.values()]
        connection.execute(
            sa.text("DELETE FROM events WHERE mentor_text = 'Arjun' AND title LIKE 'Git study%'")
        )
        connection.execute(sa.text("DELETE FROM profiles WHERE email = ANY(:e)"), {"e": emails})
        connection.execute(sa.text("DELETE FROM allowlist WHERE email = ANY(:e)"), {"e": emails})


def _cookie(person: tuple[str, str]) -> dict[str, str]:
    user_id, email = person
    claims = {"sub": user_id, "email": email, "aud": "authenticated", "exp": int(time.time()) + 600}
    return {"sb-access-token": jwt.encode(claims, SECRET, algorithm="HS256")}


def test_a_lead_creates_an_event_and_sees_its_stages(
    client: TestClient, people: dict[str, tuple[str, str]], engine: Engine
) -> None:
    client.cookies.update(_cookie(people["lead"]))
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
    client.cookies.update(_cookie(people["lead"]))
    client.post("/events", data=FORM)
    assert "Git study jam" in client.get("/events").text


def test_a_bad_form_is_shown_again_with_every_problem_and_saves_nothing(
    client: TestClient, people: dict[str, tuple[str, str]], engine: Engine
) -> None:
    client.cookies.update(_cookie(people["lead"]))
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
    client.cookies.update(_cookie(people["lead"]))
    title = '<script>alert("x")</script>'
    response = client.post("/events", data={**FORM, "title": title, "venue": ""})
    assert "<script>alert" not in response.text
    assert "&lt;script&gt;" in response.text


def test_a_volunteer_cannot_create_an_event(
    client: TestClient, people: dict[str, tuple[str, str]], engine: Engine
) -> None:
    client.cookies.update(_cookie(people["volunteer"]))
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
    client.cookies.update(_cookie(stranger))
    assert client.get("/events").status_code == 403


def test_an_unknown_event_is_a_404(client: TestClient, people: dict[str, tuple[str, str]]) -> None:
    client.cookies.update(_cookie(people["lead"]))
    assert client.get(f"/events/{uuid.uuid4()}").status_code == 404
