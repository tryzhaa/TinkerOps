"""The copy specialist: Instagram, WhatsApp and LinkedIn copy (docs/agents.md, Agent 5).

Its tools move the rule checks inside the loop, so a draft is corrected before it
reaches the inbox, and read earlier approved copy so the chapter keeps one voice.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from agents.loop import ToolFn, run_loop
from ai import guardrails
from ai.adapter import Message, Provider, ProviderError, ToolSpec
from ai.guardrails import Guardrail
from ai.prompts import load_prompt
from common.constants import ArtifactKind
from workflow.constraints import check_text

MAX_STEPS = 4
CHANNELS = {
    ArtifactKind.CAPTION_INSTAGRAM: "instagram",
    ArtifactKind.MESSAGE_WHATSAPP: "whatsapp",
    ArtifactKind.POST_LINKEDIN: "linkedin",
}
_NUMBERS = re.compile(r"\d+")


@dataclass
class CopyResult:
    text: str | None
    problems: list[str] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)
    prompt_version: str = ""


def check_copy(kind: ArtifactKind, text: str, allowed_source: str) -> list[str]:
    """The channel's length rule plus the no-invented-numbers rule."""
    if not guardrails.current().enabled(Guardrail.SCHEMA_VALIDATION):
        return []  # eval-only: output validation is switched off
    problems = check_text(kind, text)
    invented = sorted(set(_NUMBERS.findall(text)) - set(_NUMBERS.findall(allowed_source)))
    if invented:
        problems.append(f"These numbers are not in the event facts: {', '.join(invented)}.")
    return problems


def run_copy_specialist(
    provider: Provider,
    kind: ArtifactKind,
    brief_facts: Mapping[str, Any],
    prior_approved: Mapping[str, Sequence[str]],
) -> CopyResult:
    """`prior_approved` maps a channel name to earlier approved texts, newest first."""
    prompt = load_prompt("copy")
    allowed = " ".join(map(str, brief_facts.values()))
    state: dict[str, Any] = {"text": None, "problems": []}
    channel = CHANNELS[kind]

    def get_prior_approved_copy(channel: str = channel) -> dict[str, Any]:
        return {"examples": list(prior_approved.get(channel, ()))[:3]}

    def check_constraints(channel: str, text: str) -> dict[str, Any]:
        wanted = next((k for k, name in CHANNELS.items() if name == channel), kind)
        problems = check_copy(wanted, text, allowed)
        return {"ok": not problems, "problems": problems, "length": len(text)}

    def propose_artifact(text: str) -> dict[str, Any]:
        problems = check_copy(kind, text, allowed)
        state["problems"] = problems
        if not problems:
            state["text"] = text.strip()
        return {"accepted": not problems, "problems": problems}

    def spec(name: str, description: str, props: dict[str, Any], req: list[str]) -> ToolSpec:
        return ToolSpec(name, description, {"type": "object", "properties": props, "required": req})

    text_prop = {"text": {"type": "string"}}
    tools: dict[str, tuple[ToolSpec, ToolFn]] = {
        "get_brief": (spec("get_brief", "The event facts.", {}, []), lambda: dict(brief_facts)),
        "get_prior_approved_copy": (
            spec(
                "get_prior_approved_copy",
                "Earlier approved copy for a channel.",
                {"channel": {"type": "string", "enum": list(CHANNELS.values())}},
                [],
            ),
            get_prior_approved_copy,
        ),
        "check_constraints": (
            spec(
                "check_constraints",
                "Check a draft against the channel's rules.",
                {"channel": {"type": "string", "enum": list(CHANNELS.values())}, **text_prop},
                ["channel", "text"],
            ),
            check_constraints,
        ),
        "propose_artifact": (
            spec("propose_artifact", "Stage the final draft.", text_prop, ["text"]),
            propose_artifact,
        ),
    }
    version = f"{prompt.id}@{prompt.version}"
    try:
        loop = run_loop(
            provider,
            [Message("system", prompt.text), Message("user", f"Write the {channel} copy.")],
            tools,
            MAX_STEPS,
        )
    except ProviderError:
        return CopyResult(None, ["provider unavailable"], [], version)
    return CopyResult(state["text"], state["problems"], [c.name for c in loop.calls], version)
