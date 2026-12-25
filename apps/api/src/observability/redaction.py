"""Redaction applied before anything leaves the process (docs/security-privacy.md).

One scrubber for Sentry events, Langfuse span metadata and prompts, so the rule
is stated once. It removes emails, phone numbers, OTPs and key-like tokens.
Anything not matched is the caller's responsibility: free text from a brief
must not be put into span metadata at all.
"""

import re
from collections.abc import Mapping
from typing import Any

REDACTED = "[redacted]"

_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
# Indian and international phone shapes: optional +91 / 0 prefix, 10 digits.
_PHONE = re.compile(r"(?<!\d)(?:\+?91[\s\-]?|0)?[6-9]\d{4}[\s\-]?\d{5}(?!\d)")
# A 4-8 digit code near the word otp / code / verification.
_OTP = re.compile(r"(?i)\b(otp|code|verification)\b([^0-9]{0,20})(\d{4,8})\b")
# Common key shapes: sk-..., AIza..., eyJ... (JWT), long hex/base64-ish runs.
_KEYS = re.compile(
    r"\b(?:sk-[A-Za-z0-9_\-]{16,}|AIza[0-9A-Za-z_\-]{20,}|eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"
    r"\.[A-Za-z0-9_\-]*|[A-Fa-f0-9]{32,}|[A-Za-z0-9+/_\-]{40,}={0,2})\b"
)

_SENSITIVE_KEYS = frozenset(
    {
        "password",
        "secret",
        "token",
        "authorization",
        "cookie",
        "set-cookie",
        "api_key",
        "apikey",
        "otp",
        "email",
        "phone",
        "session",
    }
)


def scrub_text(text: str) -> str:
    text = _EMAIL.sub(REDACTED, text)
    text = _OTP.sub(lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}", text)
    text = _KEYS.sub(REDACTED, text)
    return _PHONE.sub(REDACTED, text)


def scrub(value: Any) -> Any:
    """Recursively scrub strings, and blank values under sensitive key names."""
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, Mapping):
        return {
            key: (REDACTED if str(key).lower() in _SENSITIVE_KEYS else scrub(item))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [scrub(item) for item in value]
    if isinstance(value, tuple):
        return tuple(scrub(item) for item in value)
    return value


def sentry_before_send(event: dict[str, Any], _hint: Mapping[str, Any]) -> dict[str, Any]:
    """Sentry `before_send` hook: scrub the event, and drop the user object entirely."""
    event.pop("user", None)
    request = event.get("request")
    if isinstance(request, dict):
        request.pop("cookies", None)
        request.pop("data", None)
    scrubbed: dict[str, Any] = scrub(event)
    return scrubbed
