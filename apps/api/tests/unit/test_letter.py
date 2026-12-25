"""The letter template, its specialist, the storage and the helper version rule."""

import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest

from agents.letter import check_body, run_letter_specialist
from ai.adapter import ProviderError, Result, ScriptedProvider, ToolCall
from ai.fixtures import FixtureProvider
from workflow.helper_service import is_compatible, parse_version
from workflow.letter import EXTRA_MAX_CHARS, base_letter, letter_html
from workflow.storage import LocalStorage, new_key

BRIEF = {
    "title": "Git study jam",
    "event_type": "study_jam",
    "starts_at": datetime(2099, 1, 15, 9, 30, tzinfo=UTC),
    "ends_at": datetime(2099, 1, 15, 11, 30, tzinfo=UTC),
    "venue_text": "Lab 2",
    "mentor_text": "Arjun",
    "target_departments": ["CSE", "ECE"],
    "target_years": ["2"],
}
FACTS = {k: BRIEF[k] for k in ("title", "event_type", "venue_text", "mentor_text")}


def test_the_base_letter_uses_chapter_time_and_the_facts() -> None:
    text = base_letter(BRIEF, "TinkerHub Demo", "Asia/Kolkata")
    assert "Thursday, 15 January 2099 at 3:00 PM to 5:00 PM" in text
    assert "Lab 2" in text and "Arjun" in text and "CSE, ECE (year 2)" in text
    assert text.startswith("To,\nThe Principal")


def test_extra_details_go_in_their_own_paragraph_only_when_given() -> None:
    assert "Bring ID." in base_letter(BRIEF, "C", "Asia/Kolkata", " Bring ID. ")
    assert base_letter(BRIEF, "C", "Asia/Kolkata", "  ") == base_letter(BRIEF, "C", "Asia/Kolkata")


def test_the_letter_html_escapes_the_text() -> None:
    html = letter_html("Dear <b>Sir</b>\n\nSecond", "C")
    assert "&lt;b&gt;" in html and "<b>" not in html and html.count("<p>") >= 2


@pytest.mark.parametrize(
    ("text", "fragment"),
    [
        ("", "empty"),
        ("x" * (EXTRA_MAX_CHARS + 1), "limit"),
        ("see https://example.com", "links"),
        ("We expect 300 students", "300"),
    ],
)
def test_check_body_rejects(text: str, fragment: str) -> None:
    assert any(fragment in p for p in check_body(text, "Bring laptops"))


def test_check_body_allows_numbers_from_the_leads_own_text() -> None:
    assert check_body("Doors open at 2.", "Doors open at 2") == []


def test_the_specialist_returns_a_checked_paragraph() -> None:
    provider = ScriptedProvider(
        [
            Result(
                tool_calls=(ToolCall("propose_letter_body", {"text": "Please keep Lab 2 open."}),)
            ),
            Result(text="done"),
        ]
    )
    result = run_letter_specialist(provider, FACTS, "keep lab open")
    assert result.body == "Please keep Lab 2 open." and result.prompt_version.startswith("letter@")


def test_a_rejected_paragraph_leaves_no_body_so_the_caller_falls_back() -> None:
    provider = ScriptedProvider(
        [
            Result(tool_calls=(ToolCall("propose_letter_body", {"text": "Expect 900 guests"}),)),
            Result(text="done"),
        ]
    )
    result = run_letter_specialist(provider, FACTS, "keep lab open")
    assert result.body is None and result.problems


def test_a_provider_failure_leaves_no_body() -> None:
    provider = ScriptedProvider([ProviderError("down")])
    assert run_letter_specialist(provider, FACTS, "x").body is None


def test_the_fixture_provider_is_deterministic() -> None:
    a = run_letter_specialist(FixtureProvider(), FACTS, "Bring laptops.")
    b = run_letter_specialist(FixtureProvider(), FACTS, "Bring laptops.")
    assert a.body == b.body == "Bring laptops."
    reply = FixtureProvider().generate([])
    assert "no fixture" in (reply.text or "")


def test_local_storage_round_trips_and_refuses_escapes(tmp_path: Path) -> None:
    store = LocalStorage(tmp_path)
    key = new_key(uuid.uuid4(), "letter_pdf", "pdf")
    assert store.get(store.put(key, b"abc")) == b"abc"
    with pytest.raises(ValueError, match="escapes"):
        store.put("../outside", b"x")
    with pytest.raises(ValueError, match="escapes"):
        store.get("../../etc/passwd")


@pytest.mark.parametrize(
    ("version", "ok"),
    [
        ("1.0.0", True),
        ("1.4.2", True),
        ("0.9.0", False),
        ("2.0.0", False),
        ("junk", False),
        ("", False),
    ],
)
def test_helper_versions(version: str, ok: bool) -> None:
    assert is_compatible(version) is ok
    assert (parse_version(version) is None) is (version in ("junk", ""))


def test_supabase_storage_talks_to_the_object_api_with_the_service_key() -> None:
    import httpx

    from workflow.storage import SupabaseStorage, storage_from_env

    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"stored-bytes")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    store = SupabaseStorage("https://x.supabase.co/", "svc-key", "artifacts", client)
    assert store.put("e/letter.pdf", b"abc") == "e/letter.pdf"
    assert store.get("e/letter.pdf") == b"stored-bytes"
    put, get = seen
    assert str(put.url) == "https://x.supabase.co/storage/v1/object/artifacts/e/letter.pdf"
    assert put.headers["authorization"] == "Bearer svc-key" and put.headers["x-upsert"] == "true"
    assert get.method == "GET"
    assert isinstance(storage_from_env(), LocalStorage)


def test_the_environment_selects_supabase_storage(monkeypatch) -> None:
    from workflow.storage import SupabaseStorage, storage_from_env

    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "k")
    monkeypatch.setenv("STORAGE_BUCKET", "artifacts")
    assert isinstance(storage_from_env(), SupabaseStorage)
