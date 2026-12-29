"""The brainstorming agent: ideas for the next event (docs/agents.md, later-phase agent).

One call, structured output, no loop - the planner's shape. It reads what the lead
typed, the titles of events already run and, optionally, text from an uploaded document
of example events. It returns ideas to look at; nothing is created from them until the
lead picks one and the command box turns it into a brief like any other.

Everything the model returns is validated here: the type and mode must be members of the
fixed lists, text is length-capped, and an idea that fails is dropped, never repaired.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from ai.adapter import Message, Provider, ProviderError, generate
from ai.prompts import load_prompt
from common.constants import EventMode, EventType

MAX_IDEAS = 5
MAX_TITLES = 15

IDEAS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "ideas": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "event_type": {"type": "string", "enum": [t.value for t in EventType]},
                    "mode": {"type": "string", "enum": [m.value for m in EventMode]},
                    "pitch": {"type": "string"},
                    "why": {"type": "string"},
                    "budget": {"type": "integer"},
                    "audience": {"type": "string"},
                    "inspired_by": {"type": "string"},
                },
                "required": ["title", "event_type", "mode", "pitch"],
            },
        }
    },
    "required": ["ideas"],
}


@dataclass(frozen=True)
class Idea:
    title: str
    event_type: EventType
    mode: EventMode
    pitch: str
    why: str = ""
    budget: int = 0
    audience: str = ""
    inspired_by: str = ""

    def as_instruction(self) -> str:
        """The sentence handed to the command box when the lead picks this idea."""
        parts = [
            f"{self.title}: {self.pitch}",
            f"Type {self.event_type.value.replace('_', ' ')}, {self.mode.value}",
        ]
        if self.audience:
            parts.append(f"for {self.audience}")
        if self.budget:
            parts.append(f"budget {self.budget} rupees")
        return ". ".join(parts)[:900]


@dataclass
class BrainstormResult:
    ideas: list[Idea] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    prompt_version: str = ""


def _text(raw: object, limit: int) -> str:
    return " ".join(str(raw or "").split())[:limit]


def parse_ideas(raw: object) -> list[Idea]:
    """Keep only well-formed ideas; drop the rest and any repeated title."""
    if isinstance(raw, Mapping):
        raw = raw.get("ideas")
    if not isinstance(raw, Sequence) or isinstance(raw, str):
        return []
    ideas: list[Idea] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        try:
            kind, mode = EventType(item.get("event_type")), EventMode(item.get("mode"))
        except ValueError:
            continue  # outside the fixed lists: dropped, never repaired
        title, pitch = _text(item.get("title"), 80), _text(item.get("pitch"), 200)
        if not title or not pitch or title.lower() in seen:
            continue
        budget = item.get("budget")
        seen.add(title.lower())
        ideas.append(
            Idea(
                title=title,
                event_type=kind,
                mode=mode,
                pitch=pitch,
                why=_text(item.get("why"), 160),
                budget=budget if isinstance(budget, int) and 0 <= budget <= 1_000_000 else 0,
                audience=_text(item.get("audience"), 60),
                inspired_by=_text(item.get("inspired_by"), 80),
            )
        )
        if len(ideas) == MAX_IDEAS:
            break
    return ideas


def run_brainstorm(
    provider: Provider,
    wanted: str,
    past_titles: Sequence[str] = (),
    examples: str = "",
) -> BrainstormResult:
    """`wanted` and `examples` must already be scrubbed of contact details by the caller."""
    prompt = load_prompt("brainstorm")
    version = f"{prompt.id}@{prompt.version}"
    payload = {
        "wanted": wanted or "(nothing specific: suggest what would suit a student tech chapter)",
        "already_run": [_text(t, 80) for t in past_titles[:MAX_TITLES]],
        "example_events_text": examples,
    }
    messages = [Message("system", prompt.text), Message("user", json.dumps(payload))]
    try:
        result = generate(provider, messages, schema=IDEAS_SCHEMA)
    except ProviderError as exc:
        return BrainstormResult([], [f"provider: {exc}"], version)
    ideas = parse_ideas(result.structured)
    if not ideas:
        return BrainstormResult([], ["no usable ideas came back"], version)
    return BrainstormResult(ideas, [], version)
