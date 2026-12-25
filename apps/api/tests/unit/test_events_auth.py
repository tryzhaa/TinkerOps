"""Who may reach the event pages, decided before any database is touched."""

import time

import jwt
import pytest
from fastapi.testclient import TestClient
from main import app

SECRET = "test-secret-" + "x" * 32
client = TestClient(app, follow_redirects=False)


def _token(**over: object) -> str:
    claims = {
        "sub": "11111111-1111-1111-1111-111111111111",
        "email": "lead@test.invalid",
        "aud": "authenticated",
        "exp": int(time.time()) + 600,
    }
    return jwt.encode({**claims, **over}, SECRET, algorithm="HS256")


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUPABASE_JWT_SECRET", SECRET)


def test_the_form_is_unavailable_when_sign_in_is_not_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SUPABASE_JWT_SECRET")
    assert client.get("/events/new").status_code == 503


def test_no_token_is_a_401() -> None:
    assert client.get("/events/new").status_code == 401
    assert client.get("/events").status_code == 401


def test_a_token_signed_with_another_secret_is_a_401() -> None:
    forged = jwt.encode(
        {"sub": "x", "email": "a@b.c", "aud": "authenticated"}, "nope" * 10, "HS256"
    )
    assert (
        client.get("/events/new", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    )


def test_an_expired_token_is_a_401() -> None:
    headers = {"Authorization": f"Bearer {_token(exp=int(time.time()) - 10)}"}
    assert client.get("/events/new", headers=headers).status_code == 401


def test_a_token_for_another_audience_is_a_401() -> None:
    headers = {"Authorization": f"Bearer {_token(aud='anon')}"}
    assert client.get("/events/new", headers=headers).status_code == 401


def test_a_token_without_an_email_is_a_401() -> None:
    headers = {"Authorization": f"Bearer {_token(email='')}"}
    assert client.get("/events/new", headers=headers).status_code == 401


def test_a_valid_token_in_a_cookie_shows_the_form() -> None:
    response = client.get("/events/new", cookies={"sb-access-token": _token()})
    assert response.status_code == 200
    assert '<form method="post" action="/events">' in response.text


def test_a_post_from_another_site_is_refused_before_anything_is_saved() -> None:
    response = client.post(
        "/events",
        data={"title": "x"},
        cookies={"sb-access-token": _token()},
        headers={"Origin": "https://evil.test.invalid", "Host": "tinkops.test.invalid"},
    )
    assert response.status_code == 403
