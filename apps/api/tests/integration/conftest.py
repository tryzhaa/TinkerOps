"""Fixtures for tests that drive the real app against the real database.

These commit (the app opens its own transactions), so each cleans up what it made.
"""

import time
import uuid
from collections.abc import Iterator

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
        connection.execute(sa.text("DELETE FROM events WHERE title LIKE 'Git study%'"))
        connection.execute(sa.text("DELETE FROM profiles WHERE email = ANY(:e)"), {"e": emails})
        connection.execute(sa.text("DELETE FROM allowlist WHERE email = ANY(:e)"), {"e": emails})


def cookie(person: tuple[str, str]) -> dict[str, str]:
    user_id, email = person
    claims = {"sub": user_id, "email": email, "aud": "authenticated", "exp": int(time.time()) + 600}
    return {"sb-access-token": jwt.encode(claims, SECRET, algorithm="HS256")}
