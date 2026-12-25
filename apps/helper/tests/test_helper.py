"""The helper against a mocked server, and a real browser render."""

import json

import httpx
import pytest

from helper import VERSION
from helper.client import HelperClient
from helper.main import run, work_once
from helper.render import render


def _client(handler) -> HelperClient:
    http = httpx.Client(base_url="http://api", transport=httpx.MockTransport(handler))
    return HelperClient("http://api", "tok", http)


def test_requests_carry_the_token_and_version() -> None:
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"job": None})

    client = _client(handler)
    assert client.claim() is None
    assert seen[0].headers["authorization"] == "Bearer tok"
    assert seen[0].headers["x-helper-version"] == VERSION


def test_a_job_is_done_and_submitted() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path, request.content))
        if request.url.path == "/helper/claim":
            job = {"id": "j1", "kind": "render_letter", "payload": {"html": "<p>x</p>"}}
            return httpx.Response(200, json={"job": job})
        return httpx.Response(200, json={})

    assert work_once(_client(handler), {"render_letter": lambda p, _: b"%PDF" + p["html"].encode()})
    assert calls[-1] == ("/helper/jobs/j1/result", b"%PDF<p>x</p>")


def test_a_crash_reports_only_the_error_class() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path, request.content))
        if request.url.path == "/helper/claim":
            return httpx.Response(
                200, json={"job": {"id": "j2", "kind": "render_letter", "payload": {}}}
            )
        return httpx.Response(200, json={})

    def boom(_: dict, __) -> bytes:
        raise RuntimeError("secret page text")

    assert work_once(_client(handler), {"render_letter": boom})
    path, body = calls[-1]
    assert path == "/helper/jobs/j2/fail" and json.loads(body) == {"error": "RuntimeError"}


def test_an_unknown_job_kind_is_failed_not_ignored() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        job = {"id": "j3", "kind": "portal_fill", "payload": {}}
        return httpx.Response(200, json={"job": job})

    work_once(_client(handler), {})
    assert calls[-1] == "/helper/jobs/j3/fail"


def test_an_empty_queue_sleeps_and_a_loop_beats() -> None:
    paths, naps = [], []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(200, json={"job": None})

    run(_client(handler), sleep=naps.append, forever=False)
    assert paths == ["/helper/heartbeat", "/helper/claim"] and naps == [5]


def test_the_server_refusing_the_version_raises() -> None:
    client = _client(lambda _: httpx.Response(426, json={"detail": "the helper needs updating"}))
    with pytest.raises(httpx.HTTPStatusError):
        client.claim()


def test_a_real_browser_renders_a_pdf_and_a_png() -> None:
    html = "<h1>Hello</h1>"
    assert render(html, "pdf").startswith(b"%PDF")
    assert render(html, "png", "story").startswith(b"\x89PNG")
    with pytest.raises(ValueError, match="cannot render"):
        render(html, "gif")
