"""Sign in with Google, through Supabase, with no JavaScript in the page.

The flow is PKCE: the server keeps a random `verifier` in a short-lived cookie, sends
the browser to Supabase with only its hash, and when Google sends the person back with
a one-time `code`, swaps code + verifier for the access token. The token goes into the
cookie `routes.auth` already reads. Whether the person may do anything is still decided
by the allowlist in the database, not here: a Google account that is not on it signs in
and then gets a 403.
"""

import base64
import hashlib
import os
import secrets
from html import escape
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from routes.auth import COOKIE
from routes.events import _page

router = APIRouter()

PKCE_COOKIE = "sb-pkce"


def _app_url() -> str:
    """Where this app is reached from outside. Must be allowed in Supabase's redirect URLs."""
    return os.environ.get("APP_URL", "http://localhost:8000").rstrip("/")


def _secure() -> bool:
    return _app_url().startswith("https://")


def _config() -> tuple[str, str] | None:
    url, key = os.environ.get("SUPABASE_URL"), os.environ.get("SUPABASE_ANON_KEY")
    return (url.rstrip("/"), key) if url and key else None


def _problem(message: str, status: int) -> HTMLResponse:
    body = (
        f'<h1>Sign in</h1><div class="errors">{escape(message)}</div>'
        '<p><a href="/login">Try again</a></p>'
    )
    return _page("Sign in", body, status)


@router.get("/login", response_class=HTMLResponse)
def login() -> HTMLResponse:
    body = """<h1>Sign in</h1>
<p>Use the Google account your chapter lead added to the list.</p>
<p><a href="/auth/google/start"><button type="button">Sign in with Google</button></a></p>"""
    return _page("Sign in", body)


@router.get("/auth/google/start", response_model=None)
def start() -> Response:
    config = _config()
    if config is None:
        return _problem("Sign-in is not configured on this server.", 503)
    base, _ = config
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    query = urlencode(
        {
            "provider": "google",
            "redirect_to": f"{_app_url()}/auth/callback",
            "code_challenge": challenge.rstrip(b"=").decode(),
            "code_challenge_method": "s256",
        }
    )
    response = RedirectResponse(f"{base}/auth/v1/authorize?{query}", status_code=303)
    response.set_cookie(
        PKCE_COOKIE, verifier, max_age=600, httponly=True, samesite="lax",
        secure=_secure(), path="/auth",
    )  # fmt: skip
    return response


@router.get("/auth/callback", response_model=None)
def callback(request: Request, code: str | None = None) -> Response:
    config = _config()
    if config is None:
        return _problem("Sign-in is not configured on this server.", 503)
    verifier = request.cookies.get(PKCE_COOKIE)
    if not code or not verifier:
        return _problem("Sign-in did not finish. Please start again.", 400)
    base, key = config
    try:
        reply = httpx.post(
            f"{base}/auth/v1/token",
            params={"grant_type": "pkce"},
            headers={"apikey": key},
            json={"auth_code": code, "code_verifier": verifier},
            timeout=15,
        )
    except httpx.HTTPError:
        return _problem("Could not reach the sign-in service. Please try again.", 502)
    token = reply.json().get("access_token") if reply.status_code == 200 else None
    if not token:
        return _problem("Sign-in was refused. Please start again.", 401)
    lifetime = int(reply.json().get("expires_in") or 3600)
    response = RedirectResponse("/events", status_code=303)
    response.set_cookie(
        COOKIE, token, max_age=lifetime, httponly=True, samesite="lax",
        secure=_secure(), path="/",
    )  # fmt: skip
    response.delete_cookie(PKCE_COOKIE, path="/auth")
    return response


@router.get("/logout")
def logout() -> RedirectResponse:
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(COOKIE)
    return response
