"""Fixtures for tests that drive the real app against the real database.

These commit (the app opens its own transactions), so each cleans up what it made.
"""

import time
import uuid
from collections.abc import Iterator
from pathlib import Path

import jwt
import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from main import app
from sqlalchemy.engine import Engine

from common.constants import Role
from routes import db as routes_db
from routes.storage_dep import get_storage
from tests.conftest import CHAPTER_ID, TEST_EMAIL_DOMAIN
from workflow.storage import LocalStorage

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
