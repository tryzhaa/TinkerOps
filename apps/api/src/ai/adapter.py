"""The one interface every AI call goes through (docs/agents.md, Model adapter).

Agents talk to `Provider.generate` and nothing else, so the model behind it can
be swapped by configuration. A provider declares what it supports; the caller
checks capabilities rather than assuming them.

`ScriptedProvider` replays fixed responses. It backs the unit tests, the eval
harness's offline mode, and dry-run rehearsals, so none of those spend quota or
vary between runs (docs/testing-strategy.md).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class Message:
    role: str  # "system" | "user" | "assistant" | "tool"
    content: str
    name: str | None = None  # the tool, for role == "tool"
    arguments: Mapping[str, Any] | None = None  # the call's arguments, for role == "tool"
    signature: str | None = None  # the provider's opaque token for that call, to replay it


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: Mapping[str, Any]  # JSON Schema


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: Mapping[str, Any]
    signature: str | None = None  # opaque provider token that must accompany a replayed call


@dataclass(frozen=True)
class Result:
    text: str | None = None
    tool_calls: tuple[ToolCall, ...] = ()
    structured: Any = None  # parsed JSON when a schema was requested
    prompt_tokens: int = 0
    completion_tokens: int = 0


@dataclass(frozen=True)
class Capabilities:
    tools: bool = True
    json_schema: bool = True
    vision: bool = False


class ProviderError(Exception):
    """The provider failed or is rate limited. Callers fall back, never retry blindly."""


class Provider(Protocol):
    capabilities: Capabilities

    def generate(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec] | None = None,
        schema: Mapping[str, Any] | None = None,
        vision: bool = False,
    ) -> Result: ...


def generate(
    provider: Provider,
    messages: Sequence[Message],
    tools: Sequence[ToolSpec] | None = None,
    schema: Mapping[str, Any] | None = None,
    vision: bool = False,
) -> Result:
    """`generate(messages, tools=None, schema=None, vision=False) -> Result`, checked.

    Refuses a request the provider cannot serve, so an unsupported feature is a
    loud error at the call site and not a silently ignored argument.
    """
    caps = provider.capabilities
    if tools and not caps.tools:
        raise ProviderError("this provider does not support tool calls")
    if schema and not caps.json_schema:
        raise ProviderError("this provider does not support structured output")
    if vision and not caps.vision:
        raise ProviderError("this provider does not support images")
    return provider.generate(messages, tools=tools, schema=schema, vision=vision)


@dataclass
class ScriptedProvider:
    """Replays `script` in order; running out of script is an error, not a guess."""

    script: list[Result | Exception]
    capabilities: Capabilities = field(default_factory=Capabilities)
    calls: list[Sequence[Message]] = field(default_factory=list)

    def generate(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec] | None = None,  # noqa: ARG002
        schema: Mapping[str, Any] | None = None,  # noqa: ARG002
        vision: bool = False,  # noqa: ARG002
    ) -> Result:
        self.calls.append(tuple(messages))
        if not self.script:
            raise ProviderError("scripted provider has no more responses")
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step
