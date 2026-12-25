"""A deterministic stand-in for the AI provider, used by dry-run events.

A rehearsal must burn no free-tier quota and give the same result every time
(docs/testing-strategy.md, Layer 4). This replies to each agent by the tools it is
offered, with fixed text built only from what the agent was shown.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from ai.adapter import Capabilities, Message, Result, ToolCall, ToolSpec


class FixtureProvider:
    capabilities = Capabilities(tools=True, json_schema=True, vision=False)

    def generate(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec] | None = None,
        schema: Mapping[str, Any] | None = None,  # noqa: ARG002
        vision: bool = False,  # noqa: ARG002
    ) -> Result:
        names = {t.name for t in tools or ()}
        used = [m for m in messages if m.role == "tool"]
        if "propose_letter_body" in names:
            if not used:
                extra = next(m.content for m in messages if m.role == "user")
                text = extra.split("\n", 1)[-1].strip()
                return Result(tool_calls=(ToolCall("propose_letter_body", {"text": text}),))
            return Result(text="done")
        for handler in _HANDLERS:
            result = handler(names, messages, used)
            if result is not None:
                return result
        return Result(text="Dry run: no fixture for this call.")


_HANDLERS: list[Any] = []


def register_handler(handler: Any) -> None:
    """Later agents (copy, poster brief) add their own fixture behaviour here."""
    _HANDLERS.append(handler)
