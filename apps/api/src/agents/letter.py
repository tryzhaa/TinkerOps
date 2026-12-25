"""Agent 3 (letter specialist, docs/agents.md): words the lead's extra details.

A small tool-using agent with a hard step limit of 4. `propose_letter_body` is the
in-loop rule check: the model sees what is wrong with a draft and fixes it, so the
text reaches the approval inbox correct. The same rules run in code again here, so
a model that ignores the check still cannot get a bad paragraph into the letter.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from agents.loop import ToolFn, run_loop
from ai import guardrails
from ai.adapter import Message, Provider, ProviderError, ToolSpec
from ai.guardrails import Guardrail
from ai.prompts import load_prompt
from workflow.letter import EXTRA_MAX_CHARS, TEMPLATE_ID

MAX_STEPS = 4
_NUMBERS = re.compile(r"\d+")
_LINKS = re.compile(r"https?://|www\.|@[\w.]+\.\w+", re.IGNORECASE)


def check_body(text: str, allowed_source: str) -> list[str]:
    """Rule problems with a proposed paragraph. Empty means it may go in the letter."""
    if not guardrails.current().enabled(Guardrail.SCHEMA_VALIDATION):
        return []  # eval-only: output validation is switched off
    problems = []
    if not text.strip():
        problems.append("The paragraph is empty.")
    if len(text) > EXTRA_MAX_CHARS:
        problems.append(f"{len(text)} characters; the limit is {EXTRA_MAX_CHARS}.")
    if _LINKS.search(text):
        problems.append("Do not include links or email addresses.")
    known = set(_NUMBERS.findall(allowed_source))
    invented = sorted(set(_NUMBERS.findall(text)) - known)
    if invented:
        problems.append(f"These numbers are not in the lead's facts: {', '.join(invented)}.")
    return problems


@dataclass
class LetterResult:
    body: str | None
    problems: list[str] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)
    prompt_version: str = ""


def run_letter_specialist(
    provider: Provider, brief_facts: Mapping[str, Any], extra_details: str
) -> LetterResult:
    """Returns the worded paragraph, or `body=None` so the caller falls back to the lead's text."""
    prompt = load_prompt("letter")
    # The only text a number may come from: the facts and what the lead typed.
    allowed = " ".join([extra_details, *map(str, brief_facts.values())])
    state: dict[str, Any] = {"body": None, "problems": []}

    def get_brief() -> dict[str, Any]:
        return dict(brief_facts)

    def get_letter_template() -> dict[str, Any]:
        return {"template": TEMPLATE_ID, "slot": "extra", "max_chars": EXTRA_MAX_CHARS}

    def propose_letter_body(text: str) -> dict[str, Any]:
        problems = check_body(text, allowed)
        state["problems"] = problems
        if not problems:
            state["body"] = text.strip()
        return {"accepted": not problems, "problems": problems}

    def spec(name: str, description: str, props: dict[str, Any], req: list[str]) -> ToolSpec:
        return ToolSpec(name, description, {"type": "object", "properties": props, "required": req})

    tools: dict[str, tuple[ToolSpec, ToolFn]] = {
        "get_brief": (spec("get_brief", "The event facts.", {}, []), get_brief),
        "get_letter_template": (
            spec("get_letter_template", "The template's slot and limit.", {}, []),
            get_letter_template,
        ),
        "propose_letter_body": (
            spec(
                "propose_letter_body",
                "Stage the paragraph.",
                {"text": {"type": "string"}},
                ["text"],
            ),
            propose_letter_body,
        ),
    }
    try:
        loop = run_loop(
            provider,
            [
                Message("system", prompt.text),
                Message("user", f"Extra details to word:\n{extra_details}"),
            ],
            tools,
            MAX_STEPS,
        )
    except ProviderError:
        return LetterResult(None, ["provider unavailable"], [], f"{prompt.id}@{prompt.version}")
    return LetterResult(
        state["body"],
        state["problems"],
        [c.name for c in loop.calls],
        f"{prompt.id}@{prompt.version}",
    )
