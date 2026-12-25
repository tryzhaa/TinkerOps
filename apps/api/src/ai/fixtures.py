"""A deterministic stand-in for the AI provider, used by dry-run events.

A rehearsal must burn no free-tier quota and give the same result every time
(docs/testing-strategy.md, Layer 4). This replies to each agent by the tools it is
offered, with fixed text built only from what the agent was shown.
"""

import json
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
        if "propose_poster_brief" in names or "propose_artifact" in names:
            return _fixture_agent(names, messages, used)
        for handler in _HANDLERS:
            result = handler(names, messages, used)
            if result is not None:
                return result
        return Result(text="Dry run: no fixture for this call.")


_HANDLERS: list[Any] = []


def register_handler(handler: Any) -> None:
    """Later agents (copy, poster brief) add their own fixture behaviour here."""
    _HANDLERS.append(handler)


def _fixture_agent(names: set[str], messages: Sequence[Message], used: Sequence[Message]) -> Result:
    """Fixed replies for the poster and copy specialists, built only from `get_brief`."""
    if not used:
        return Result(tool_calls=(ToolCall("get_brief", {}),))
    if len(used) > 1:
        return Result(text="done")
    brief = json.loads(used[0].content)
    title = str(brief.get("title", "Event"))
    if "propose_poster_brief" in names:
        args = {"layout": "bold-band", "colour": "midnight", "headline": title[:60]}
        return Result(tool_calls=(ToolCall("propose_poster_brief", args),))
    wanted = next((m.content for m in messages if m.role == "user"), "")
    where = brief.get("venue_text") or "online"
    text = f"{title} at {where}. Join us!"
    if "whatsapp" in wanted:
        text = f"*{title}*\n{where}\nSee you there!"
    return Result(tool_calls=(ToolCall("propose_artifact", {"text": text}),))
