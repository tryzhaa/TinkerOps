"""The poster-brief specialist: picks from fixed layouts and colours (docs/agents.md, Agent 4)."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from agents.loop import ToolFn, run_loop
from ai.adapter import Message, Provider, ProviderError, ToolSpec
from ai.prompts import load_prompt
from workflow.poster import LAYOUTS, PALETTE, check_choice

MAX_STEPS = 4


@dataclass
class PosterResult:
    choice: dict[str, str] | None
    problems: list[str] = field(default_factory=list)
    prompt_version: str = ""


def run_poster_specialist(provider: Provider, brief_facts: Mapping[str, Any]) -> PosterResult:
    prompt = load_prompt("poster_brief")
    state: dict[str, Any] = {"choice": None, "problems": []}

    def propose_poster_brief(layout: str, colour: str, headline: str) -> dict[str, Any]:
        problems = check_choice(layout, colour, headline)
        state["problems"] = problems
        if not problems:
            state["choice"] = {"layout": layout, "colour": colour, "headline": headline.strip()}
        return {"accepted": not problems, "problems": problems}

    def spec(name: str, description: str, props: dict[str, Any], req: list[str]) -> ToolSpec:
        return ToolSpec(name, description, {"type": "object", "properties": props, "required": req})

    tools: dict[str, tuple[ToolSpec, ToolFn]] = {
        "get_brief": (spec("get_brief", "The event facts.", {}, []), lambda: dict(brief_facts)),
        "list_layouts": (spec("list_layouts", "The layouts.", {}, []), lambda: dict(LAYOUTS)),
        "list_palette": (
            spec("list_palette", "The colour names.", {}, []),
            lambda: {"colours": list(PALETTE)},
        ),
        "propose_poster_brief": (
            spec(
                "propose_poster_brief",
                "Stage the choice.",
                {
                    "layout": {"type": "string", "enum": list(LAYOUTS)},
                    "colour": {"type": "string", "enum": list(PALETTE)},
                    "headline": {"type": "string"},
                },
                ["layout", "colour", "headline"],
            ),
            propose_poster_brief,
        ),
    }
    version = f"{prompt.id}@{prompt.version}"
    try:
        run_loop(
            provider,
            [Message("system", prompt.text), Message("user", "Choose the poster for this event.")],
            tools,
            MAX_STEPS,
        )
    except ProviderError:
        return PosterResult(None, ["provider unavailable"], version)
    return PosterResult(state["choice"], state["problems"], version)
