"""Sign in with Google (PKCE through Supabase) and token checks for both key types."""

import base64
import hashlib
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from main import app

from routes import auth, login

BASE = "https://proj.supabase.co"
ANON = "public-anon-key"
client = TestClient(app, follow_redirects=False)
PRIVATE = ec.generate_private_key(ec.SECP256R1())


def _token(key: object = PRIVATE, alg: str = "ES256", **over: object) -> str:
    claims = {
        "sub": "11111111-1111-1111-1111-111111111111",
        "email": "lead@test.invalid",
        "aud": "authenticated",
        "exp": int(time.time()) + 600,
    }
    return jwt.encode({**claims, **over}, key, algorithm=alg)  # type: ignore[arg-type]


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUPABASE_URL", BASE)
    monkeypatch.setenv("SUPABASE_ANON_KEY", ANON)
    monkeypatch.setenv("APP_URL", "http://localhost:8000")
    monkeypatch.delenv("SUPABASE_JWT_SECRET", raising=False)
    fake = SimpleNamespace(
        get_signing_key_from_jwt=lambda _t: SimpleNamespace(key=PRIVATE.public_key())
    )
    monkeypatch.setattr(auth, "_jwks", lambda _url: fake)


def _caller(token: str):
    return auth.caller_from(
        SimpleNamespace(headers={"authorization": f"Bearer {token}"}, cookies={})  # type: ignore[arg-type]
    )


def test_an_es256_token_from_the_project_is_accepted() -> None:
    assert _caller(_token()).email == "lead@test.invalid"


def test_a_token_signed_by_another_key_is_refused() -> None:
    other = ec.generate_private_key(ec.SECP256R1())
    with pytest.raises(auth.HTTPException) as info:
        _caller(_token(other))
    assert info.value.status_code == 401


def test_an_expired_or_wrong_audience_token_is_refused() -> None:
    for bad in (_token(exp=int(time.time()) - 5), _token(aud="anon")):
        with pytest.raises(auth.HTTPException) as info:
            _caller(bad)
        assert info.value.status_code == 401


def test_an_hs256_token_is_not_accepted_without_a_secret() -> None:
    forged = jwt.encode(
        {"sub": "x", "email": "a@b.c", "aud": "authenticated"}, "guess" * 8, algorithm="HS256"
    )
    with pytest.raises(auth.HTTPException) as info:
        _caller(forged)
    assert info.value.status_code == 401


def test_the_shared_secret_still_works_for_hs256(monkeypatch: pytest.MonkeyPatch) -> None:
    secret = "s" * 40
    monkeypatch.setenv("SUPABASE_JWT_SECRET", secret)
    assert _caller(_token(secret, "HS256")).email == "lead@test.invalid"


def test_an_unlisted_algorithm_is_refused() -> None:
    none = jwt.encode(
        {"sub": "x", "email": "a@b.c", "aud": "authenticated"}, None, algorithm="none"
    )
    with pytest.raises(auth.HTTPException):
        _caller(none)


def test_the_key_server_being_down_is_a_503_not_a_logout(monkeypatch: pytest.MonkeyPatch) -> None:
    def down(_t: str) -> None:
        raise jwt.PyJWKClientConnectionError("down")

    monkeypatch.setattr(auth, "_jwks", lambda _u: SimpleNamespace(get_signing_key_from_jwt=down))
    with pytest.raises(auth.HTTPException) as info:
        _caller(_token())
    assert info.value.status_code == 503


def test_login_page_has_the_google_button() -> None:
    page = client.get("/login")
    assert page.status_code == 200 and "/auth/google/start" in page.text


def test_start_sends_only_the_hash_and_keeps_the_verifier_in_a_cookie() -> None:
    response = client.get("/auth/google/start")
    assert response.status_code == 303
    target = urlparse(response.headers["location"])
    query = parse_qs(target.query)
    assert f"{target.scheme}://{target.netloc}{target.path}" == f"{BASE}/auth/v1/authorize"
    assert query["provider"] == ["google"]
    assert query["redirect_to"] == ["http://localhost:8000/auth/callback"]
    verifier = client.cookies.get(login.PKCE_COOKIE)
    assert verifier and verifier not in response.headers["location"]
    digest = hashlib.sha256(verifier.encode()).digest()
    assert query["code_challenge"] == [base64.urlsafe_b64encode(digest).rstrip(b"=").decode()]
    assert "httponly" in response.headers["set-cookie"].lower()


def test_callback_swaps_the_code_for_a_session_cookie(monkeypatch: pytest.MonkeyPatch) -> None:
    sent = {}

    def fake_post(url: str, **kw: object) -> httpx.Response:
        sent.update(url=url, **kw)
        return httpx.Response(200, json={"access_token": "tok-123", "expires_in": 1800})

    monkeypatch.setattr(login.httpx, "post", fake_post)
    client.cookies.clear()
    client.cookies.set(login.PKCE_COOKIE, "the-verifier", path="/auth")
    response = client.get("/auth/callback?code=abc")
    assert response.status_code == 303 and response.headers["location"] == "/events"
    assert sent["json"] == {"auth_code": "abc", "code_verifier": "the-verifier"}
    assert sent["headers"] == {"apikey": ANON} and sent["params"] == {"grant_type": "pkce"}
    cookie = response.headers.get_list("set-cookie")[0].lower()
    assert "sb-access-token=tok-123" in cookie and "httponly" in cookie and "max-age=1800" in cookie


def test_callback_without_a_code_or_verifier_is_a_clear_400() -> None:
    client.cookies.clear()
    assert client.get("/auth/callback").status_code == 400
    assert client.get("/auth/callback?code=abc").status_code == 400


def test_callback_refused_by_supabase_is_a_401(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(login.httpx, "post", lambda *_a, **_k: httpx.Response(400, json={}))
    client.cookies.set(login.PKCE_COOKIE, "v", path="/auth")
    assert client.get("/auth/callback?code=bad").status_code == 401


def test_callback_when_supabase_is_unreachable_is_a_502(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a: object, **_k: object) -> None:
        raise httpx.ConnectError("down")

    monkeypatch.setattr(login.httpx, "post", boom)
    client.cookies.set(login.PKCE_COOKIE, "v", path="/auth")
    assert client.get("/auth/callback?code=x").status_code == 502


def test_sign_in_is_503_when_not_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SUPABASE_ANON_KEY")
    assert client.get("/auth/google/start").status_code == 503
    assert client.get("/auth/callback?code=x").status_code == 503


def test_a_browser_without_a_session_is_sent_to_login_but_an_api_caller_gets_a_401() -> None:
    client.cookies.clear()
    page = client.get("/events", headers={"accept": "text/html,application/xhtml+xml"})
    assert page.status_code == 303 and page.headers["location"] == "/login"
    assert client.get("/events").status_code == 401
    assert client.get("/events", headers={"authorization": "Bearer junk"}).status_code == 401


def test_logout_clears_the_session_cookie() -> None:
    response = client.get("/logout")
    assert response.status_code == 303 and response.headers["location"] == "/login"
    assert "sb-access-token=" in response.headers["set-cookie"]
