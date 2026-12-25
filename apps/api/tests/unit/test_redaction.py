from observability.redaction import REDACTED, scrub, scrub_text, sentry_before_send


def test_emails_are_removed() -> None:
    assert "asha@example.com" not in scrub_text("contact asha@example.com now")


def test_phone_numbers_are_removed() -> None:
    for number in ("9876543210", "+91 98765 43210", "98765-43210"):
        assert number not in scrub_text(f"call {number} today")


def test_an_otp_next_to_the_word_otp_is_removed_but_ordinary_numbers_stay() -> None:
    cleaned = scrub_text("Your OTP is 482913. Room 204 holds 60 people.")
    assert "482913" not in cleaned
    assert "204" in cleaned
    assert "60 people" in cleaned


def test_key_shaped_tokens_are_removed() -> None:
    for secret in (
        "sk-abcdefghijklmnopqrstuvwxyz123456",
        "AIzaSyA1234567890abcdefghijklmnopqrstu",
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdef123456",
    ):
        assert secret not in scrub_text(f"key={secret}")


def test_sensitive_keys_are_blanked_whatever_the_value() -> None:
    cleaned = scrub({"Authorization": "Bearer x", "email": "a@b.co", "title": "Git jam"})
    assert cleaned["Authorization"] == REDACTED
    assert cleaned["email"] == REDACTED
    assert cleaned["title"] == "Git jam"


def test_nested_structures_are_scrubbed() -> None:
    cleaned = scrub({"a": [{"note": "mail me at x@y.org"}]})
    assert "x@y.org" not in str(cleaned)


def test_sentry_events_lose_the_user_object_and_request_body() -> None:
    event = {
        "user": {"email": "lead@example.com", "id": "1"},
        "request": {"cookies": "session=abc", "data": {"x": 1}, "url": "/health"},
        "message": "failed for lead@example.com",
    }
    cleaned = sentry_before_send(event, {})
    assert "user" not in cleaned
    assert "cookies" not in cleaned["request"]
    assert "data" not in cleaned["request"]
    assert "lead@example.com" not in str(cleaned)
