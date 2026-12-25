"""Agent 2: the planner (docs/agents.md, Agent 2).

One structured call, no loop. The planner is an optimisation and never a
dependency: a provider failure, a quota error or a plan that fails validation
all land on `default_plan`, so no event can be stalled by an AI outage.
"""

import json
from dataclasses import dataclass
from typing import Any

from ai.adapter import Message, Provider, ProviderError, generate
from ai.prompts import Prompt, load_prompt
from common.constants import EventMode, EventType
from workflow.plan import PlannedTask, PlanValidationError, default_plan, validate_proposed_plan
from workflow.task_catalogue import CATALOGUE

PLAN_SCHEMA: dict[str, Any] = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "task_type": {"type": "string", "enum": [t.value for t in CATALOGUE]},
            "depends_on": {"type": "array", "items": {"type": "string"}},
            "due_offset_days": {"type": ["integer", "null"]},
        },
        "required": ["task_type"],
    },
}


@dataclass(frozen=True)
class PlanOutcome:
    tasks: tuple[PlannedTask, ...]
    source: str  # "agent" or "rule": the UI says which (docs/agents.md)
    reason: str | None  # why the rule plan was used
    prompt: Prompt


def propose_plan(provider: Provider | None, mode: EventMode, event_type: EventType) -> PlanOutcome:
    prompt = load_prompt("planner")
    # Only mode and type go to the model: no title, mentor or free text.
    brief = json.dumps({"mode": mode.value, "event_type": event_type.value})
    catalogue = json.dumps([t.value for t in CATALOGUE])
    messages = [
        Message("system", prompt.text),
        Message("user", f"catalogue: {catalogue}\nevent: {brief}"),
    ]

    def fallback(reason: str) -> PlanOutcome:
        return PlanOutcome(default_plan(mode, event_type), "rule", reason, prompt)

    if provider is None:
        return fallback("no AI provider is configured")
    try:
        result = generate(provider, messages, schema=PLAN_SCHEMA)
    except ProviderError as exc:
        return fallback(f"provider: {exc}")
    raw = result.structured
    if isinstance(raw, dict):
        raw = raw.get("tasks")
    try:
        tasks = validate_proposed_plan(raw, mode)  # type: ignore[arg-type]
    except PlanValidationError as exc:
        return fallback(exc.code)
    return PlanOutcome(tasks, "agent", None, prompt)
