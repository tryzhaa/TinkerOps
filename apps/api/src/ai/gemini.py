"""The Gemini provider (free tier), behind the one adapter interface.

Configuration: `AI_PROVIDER=gemini`, `GEMINI_API_KEY`, optional `GEMINI_MODEL`.
The key travels in a header and never appears in an error, a log line or a span.
Prompts must already be free of personal data (docs/agents.md, hard rule 1); this
module only transports them.

Gemini does not accept tools and a response schema in the same request, so asking
for both is refused loudly rather than silently dropping one.
"""

import json
import os
from collections.abc import Mapping, Sequence
from typing import Any

import httpx

from ai.adapter import Capabilities, Message, ProviderError, Result, ToolCall, ToolSpec

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
DEFAULT_MODEL = "gemini-3.5-flash-lite"  # [To verify] against the free-tier list in AI Studio
_UNSUPPORTED_SCHEMA_KEYS = {"additionalProperties", "$schema", "title", "default", "examples"}


class GeminiProvider:
    capabilities = Capabilities(tools=True, json_schema=True, vision=False)

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        client: httpx.Client | None = None,
        timeout: float = 30.0,
    ) -> None:
        self._key = api_key
        self._model = model
        self._client = client or httpx.Client(timeout=timeout)

    def generate(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec] | None = None,
        schema: Mapping[str, Any] | None = None,
        vision: bool = False,  # noqa: ARG002 - the adapter refuses vision before this point
    ) -> Result:
        if tools and schema:
            raise ProviderError("gemini cannot take tools and a response schema together")
        body = _request_body(messages, tools, schema)
        try:
            response = self._client.post(
                ENDPOINT.format(model=self._model),
                json=body,
                headers={"x-goog-api-key": self._key},
            )
        except httpx.HTTPError as exc:
            raise ProviderError(f"gemini request failed: {type(exc).__name__}") from None
        if response.status_code == 429:
            raise ProviderError("AI limit reached")
        if response.status_code >= 400:
            raise ProviderError(f"gemini returned {response.status_code}: {_reason(response)}")
        return _parse(response.json(), expect_json=schema is not None)


def _reason(response: httpx.Response) -> str:
    try:
        return str(response.json()["error"]["message"])[:200]
    except (ValueError, KeyError, TypeError):
        return "no detail"


def _clean_schema(node: Any) -> Any:
    if isinstance(node, dict):
        out: dict[str, Any] = {}
        for key, value in node.items():
            if key in _UNSUPPORTED_SCHEMA_KEYS:
                continue
            if key == "properties" and isinstance(value, dict):
                # These keys are field names, not schema keywords: a field called
                # "title" must survive, so only the schemas beneath them are cleaned.
                out[key] = {name: _clean_schema(sub) for name, sub in value.items()}
            else:
                out[key] = _clean_schema(value)
        kind = out.get("type")
        if isinstance(kind, list):  # ["integer", "null"] -> integer, nullable
            real = [k for k in kind if k != "null"]
            out["type"] = real[0] if real else "string"
            if "null" in kind:
                out["nullable"] = True
        return out
    if isinstance(node, list):
        return [_clean_schema(v) for v in node]
    return node


def _request_body(
    messages: Sequence[Message],
    tools: Sequence[ToolSpec] | None,
    schema: Mapping[str, Any] | None,
) -> dict[str, Any]:
    system = [m.content for m in messages if m.role == "system"]
    contents: list[dict[str, Any]] = []
    pending: list[Message] = []  # consecutive tool results are replayed as one step

    def flush() -> None:
        if not pending:
            return
        calls: list[dict[str, Any]] = []
        replies: list[dict[str, Any]] = []
        for m in pending:
            name = m.name or "tool"
            try:
                payload: Any = json.loads(m.content)
            except ValueError:
                payload = m.content
            if not isinstance(payload, dict):
                payload = {"result": payload}
            call_part: dict[str, Any] = {
                "functionCall": {"name": name, "args": dict(m.arguments or {})}
            }
            if m.signature:
                call_part["thoughtSignature"] = m.signature
            calls.append(call_part)
            replies.append({"functionResponse": {"name": name, "response": payload}})
        contents.append({"role": "model", "parts": calls})
        contents.append({"role": "user", "parts": replies})
        pending.clear()

    for m in messages:
        if m.role == "system":
            continue
        if m.role == "tool":
            pending.append(m)
            continue
        flush()
        role = "model" if m.role == "assistant" else "user"
        contents.append({"role": role, "parts": [{"text": m.content}]})
    flush()
    body: dict[str, Any] = {"contents": contents}
    if system:
        body["systemInstruction"] = {"parts": [{"text": "\n\n".join(system)}]}
    if tools:
        declarations = [
            {
                "name": t.name,
                "description": t.description,
                "parameters": _clean_schema(dict(t.parameters)),
            }
            for t in tools
        ]
        body["tools"] = [{"functionDeclarations": declarations}]
    if schema:
        body["generationConfig"] = {
            "responseMimeType": "application/json",
            "responseSchema": _clean_schema(dict(schema)),
        }
    return body


def _parse(data: Mapping[str, Any], expect_json: bool) -> Result:
    usage = data.get("usageMetadata") or {}
    prompt_tokens = int(usage.get("promptTokenCount") or 0)
    completion_tokens = int(usage.get("candidatesTokenCount") or 0)
    candidates = data.get("candidates") or []
    if not candidates:
        reason = (data.get("promptFeedback") or {}).get("blockReason", "no candidates")
        raise ProviderError(f"gemini gave no answer: {reason}")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    calls = tuple(
        ToolCall(
            p["functionCall"]["name"],
            dict(p["functionCall"].get("args") or {}),
            p.get("thoughtSignature"),
        )
        for p in parts
        if "functionCall" in p
    )
    text = "".join(p["text"] for p in parts if "text" in p) or None
    structured = None
    if expect_json:
        try:
            structured = json.loads(text or "")
        except ValueError:
            raise ProviderError("gemini did not return valid JSON") from None
    return Result(text, calls, structured, prompt_tokens, completion_tokens)


def from_env() -> GeminiProvider:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise ProviderError("GEMINI_API_KEY is not set")
    return GeminiProvider(key, os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_MODEL)
