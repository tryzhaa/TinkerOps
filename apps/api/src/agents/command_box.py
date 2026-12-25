"""Agent 1: the command box (docs/agents.md).

Turns a sentence into a brief, or applies a follow-up as a patch. The model only
calls tools; every value that reaches the brief passes through code that checks
it, so a wrong or hostile model output becomes a refused call, not a bad brief.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol

from agents.loop import LoopResult, ToolFn, run_loop
from agents.nl_dates import resolve_date as resolve_phrase
from ai.adapter import Message, Provider, ToolSpec
from ai.prompts import Prompt, load_prompt

MAX_STEPS = 6
EVENT_TYPES = ("study_jam", "workshop", "talk")
MODES = ("offline", "online")
REQUIRED = (
    "title", "event_type", "mode", "starts_at", "mentor_text",
    "budget_amount", "target_departments", "target_years",
)  # fmt: skip
ALLOWED = (*REQUIRED, "venue_text", "online_link", "ends_at", "description")


class Directory(Protocol):
    """Mentor and venue names the chapter knows (names and aliases only)."""

    def find_mentor(self, name: str) -> str | None: ...
    def find_venue(self, name: str) -> str | None: ...


def missing_fields(brief: Mapping[str, Any]) -> list[str]:
    """Required fields that are absent. Computed by code, never by the model."""
    missing = [f for f in REQUIRED if brief.get(f) in (None, "", [])]
    if brief.get("mode") == "offline" and not brief.get("venue_text"):
        missing.append("venue_text")
    if brief.get("mode") == "online" and not brief.get("online_link"):
        missing.append("online_link")
    return missing


@dataclass
class CommandBoxResult:
    brief: dict[str, Any]
    changed: list[str]
    question: str | None
    refused: list[str]
    calls: list[str]
    hit_step_limit: bool
    prompt: Prompt
    loop: LoopResult | None = None


@dataclass
class _Session:
    directory: Directory
    timezone: str
    now: datetime | None
    brief: dict[str, Any]
    resolved: set[str] = field(default_factory=set)
    changed: list[str] = field(default_factory=list)
    refused: list[str] = field(default_factory=list)
    question: str | None = None

    # -- tools ---------------------------------------------------------------
    def resolve_date(self, text: str) -> dict[str, Any]:
        base = self.brief.get("starts_at")
        found = resolve_phrase(text, self.timezone, base=base, now=self.now)
        if found.starts_at is None:
            return {"error": found.problem}
        iso = found.starts_at.isoformat()
        self.resolved.add(iso)
        return {"starts_at": iso}

    def lookup_mentor(self, name: str) -> dict[str, Any]:
        match = self.directory.find_mentor(name)
        return {"found": True, "name": match} if match else {"found": False}

    def lookup_venue(self, name: str) -> dict[str, Any]:
        match = self.directory.find_venue(name)
        return {"found": True, "name": match} if match else {"found": False}

    def get_brief(self) -> dict[str, Any]:
        return {"brief": dict(self.brief), "missing": missing_fields(self.brief)}

    def propose_brief(self, patch: Mapping[str, Any]) -> dict[str, Any]:
        for name, value in patch.items():
            clean, problem = self._check(name, value)
            if problem:
                self.refused.append(f"{name}: {problem}")
                continue
            if self.brief.get(name) != clean:
                self.brief[name] = clean
                self.changed.append(name)
        if self.brief.get("mode") == "offline":
            self.brief.pop("online_link", None)
        elif self.brief.get("mode") == "online":
            self.brief.pop("venue_text", None)
        return {"missing": missing_fields(self.brief), "refused": list(self.refused)}

    def ask_user(self, question: str, fields: list[str] | None = None) -> dict[str, Any]:
        self.question = question
        return {"asked": True, "fields": fields or []}

    # -- checks --------------------------------------------------------------
    def _check(self, name: str, value: Any) -> tuple[Any, str | None]:
        if name not in ALLOWED:
            return None, "not a brief field"
        if name in ("starts_at", "ends_at"):
            # Only an instant that resolve_date returned in this run is accepted.
            parsed = _as_instant(value)
            if parsed is None or parsed.isoformat() not in self.resolved:
                return None, "dates must come from resolve_date"
            return parsed, None
        if name == "event_type" and value not in EVENT_TYPES:
            return None, "unknown event type"
        if name == "mode" and value not in MODES:
            return None, "unknown mode"
        if name == "budget_amount":
            try:
                amount = Decimal(str(value))
            except InvalidOperation:
                return None, "not a number"
            if amount < 0 or not amount.is_finite():
                return None, "must be 0 or more"
            return amount, None
        if name in ("target_departments", "target_years"):
            items = [str(v).strip() for v in value] if isinstance(value, list) else []
            return (items, None) if items and all(items) else (None, "needs a list")
        if not isinstance(value, str) or not value.strip():
            return None, "needs text"
        return value.strip(), None


def _as_instant(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value.astimezone(UTC)
    try:
        return datetime.fromisoformat(str(value)).astimezone(UTC)
    except ValueError:
        return None


def _specs(session: _Session) -> dict[str, tuple[ToolSpec, ToolFn]]:
    def spec(name: str, description: str, props: dict[str, Any], req: list[str]) -> ToolSpec:
        return ToolSpec(name, description, {"type": "object", "properties": props, "required": req})

    text = {"type": "string"}
    return {
        "resolve_date": (
            spec("resolve_date", "Resolve the lead's date/time words.", {"text": text}, ["text"]),
            session.resolve_date,
        ),
        "lookup_mentor": (
            spec("lookup_mentor", "Match a mentor name.", {"name": text}, ["name"]),
            session.lookup_mentor,
        ),
        "lookup_venue": (
            spec("lookup_venue", "Match a venue name.", {"name": text}, ["name"]),
            session.lookup_venue,
        ),
        "get_brief": (spec("get_brief", "Current brief.", {}, []), session.get_brief),
        "propose_brief": (
            spec(
                "propose_brief",
                "Stage a brief or a patch.",
                {"patch": {"type": "object"}},
                ["patch"],
            ),
            session.propose_brief,
        ),
        "ask_user": (
            spec(
                "ask_user",
                "Ask one question listing everything missing.",
                {"question": text, "fields": {"type": "array", "items": text}},
                ["question"],
            ),
            session.ask_user,
        ),
    }


def run_command_box(
    provider: Provider,
    instruction: str,
    *,
    directory: Directory,
    timezone: str,
    brief: Mapping[str, Any] | None = None,
    now: datetime | None = None,
) -> CommandBoxResult:
    """One lead instruction in; a (possibly patched) brief and maybe a question out."""
    prompt = load_prompt("command_box")
    session = _Session(directory, timezone, now, dict(brief or {}))
    loop = run_loop(
        provider,
        [Message("system", prompt.text), Message("user", instruction)],
        _specs(session),
        MAX_STEPS,
    )
    # Never guess: if anything required is still missing and the model did not ask,
    # code asks, once, listing everything missing.
    missing = missing_fields(session.brief)
    if missing and session.question is None:
        session.question = "I still need: " + ", ".join(missing) + "."
    return CommandBoxResult(
        brief=session.brief,
        changed=session.changed,
        question=session.question,
        refused=session.refused,
        calls=[c.name for c in loop.calls],
        hit_step_limit=loop.hit_step_limit,
        prompt=prompt,
        loop=loop,
    )
