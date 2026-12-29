"""The tool-calling loop shared by the command box and the specialists.

Hard step limit, because a model that keeps calling tools must not run forever
or burn the free tier. The loop executes tools only from the allowed set; a call
to anything else is answered with an error the model can see, never executed
(docs/agents.md, hard rule 5: an agent plans, code executes).
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from ai.adapter import Message, Provider, Result, ToolCall, ToolSpec, generate

ToolFn = Callable[..., Mapping[str, Any]]


@dataclass
class LoopResult:
    text: str | None
    calls: list[ToolCall] = field(default_factory=list)
    steps: int = 0
    hit_step_limit: bool = False
    prompt_tokens: int = 0
    completion_tokens: int = 0


def run_loop(
    provider: Provider,
    messages: Sequence[Message],
    tools: Mapping[str, tuple[ToolSpec, ToolFn]],
    max_steps: int,
) -> LoopResult:
    history = list(messages)
    specs = [spec for spec, _ in tools.values()]
    out = LoopResult(text=None)
    for _ in range(max_steps):
        out.steps += 1
        result: Result = generate(provider, history, tools=specs)
        out.prompt_tokens += result.prompt_tokens
        out.completion_tokens += result.completion_tokens
        if not result.tool_calls:
            out.text = result.text
            return out
        for call in result.tool_calls:
            out.calls.append(call)
            history.append(
                Message(
                    "tool",
                    _run_tool(tools, call),
                    name=call.name,
                    arguments=call.arguments,
                    signature=call.signature,
                )
            )
    out.hit_step_limit = True
    return out


def _run_tool(tools: Mapping[str, tuple[ToolSpec, ToolFn]], call: ToolCall) -> str:
    import json

    entry = tools.get(call.name)
    if entry is None:
        return json.dumps({"error": f"unknown tool {call.name!r}"})
    try:
        return json.dumps(entry[1](**dict(call.arguments)), default=str)
    except TypeError as exc:
        return json.dumps({"error": f"bad arguments: {exc}"})
