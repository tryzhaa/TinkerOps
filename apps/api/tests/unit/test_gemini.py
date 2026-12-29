"""The Gemini adapter, tested against a mock transport: no network, no quota."""

import json

import httpx
import pytest

from ai import providers
from ai.adapter import Message, ProviderError, ToolSpec, generate
from ai.gemini import GeminiProvider


def provider(handler) -> GeminiProvider:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return GeminiProvider("secret-key-123", "test-model", client=client)


def answer(parts, usage=None):
    body = {"candidates": [{"content": {"parts": parts}}]}
    if usage:
        body["usageMetadata"] = usage
    return httpx.Response(200, json=body)


TOOL = ToolSpec(
    "get_brief",
    "The event facts.",
    {"type": "object", "properties": {}, "additionalProperties": False},
)


def test_text_answer_with_usage_and_key_in_header_only():
    seen = {}

    def handler(request):
        seen["key"] = request.headers["x-goog-api-key"]
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return answer([{"text": "hello"}], {"promptTokenCount": 7, "candidatesTokenCount": 3})

    result = generate(provider(handler), [Message("system", "be brief"), Message("user", "hi")])
    assert result.text == "hello"
    assert (result.prompt_tokens, result.completion_tokens) == (7, 3)
    assert seen["key"] == "secret-key-123"
    assert "secret-key-123" not in seen["url"]
    assert seen["body"]["systemInstruction"]["parts"][0]["text"] == "be brief"
    assert seen["body"]["contents"] == [{"role": "user", "parts": [{"text": "hi"}]}]


def test_tool_call_is_returned_and_schema_is_cleaned():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return answer([{"functionCall": {"name": "get_brief", "args": {"a": 1}}}])

    result = generate(provider(handler), [Message("user", "go")], tools=[TOOL])
    assert result.tool_calls[0].name == "get_brief"
    assert dict(result.tool_calls[0].arguments) == {"a": 1}
    declared = seen["body"]["tools"][0]["functionDeclarations"][0]["parameters"]
    assert "additionalProperties" not in declared


def test_tool_history_replays_call_then_response():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return answer([{"text": "done"}])

    history = [
        Message("user", "go"),
        Message("tool", json.dumps({"title": "Git"}), name="get_brief", arguments={"x": 1}),
    ]
    generate(provider(handler), history, tools=[TOOL])
    contents = seen["body"]["contents"]
    assert contents[1] == {
        "role": "model",
        "parts": [{"functionCall": {"name": "get_brief", "args": {"x": 1}}}],
    }
    assert contents[2]["parts"][0]["functionResponse"]["response"] == {"title": "Git"}


def test_structured_output_is_parsed():
    def handler(request):
        body = json.loads(request.content)
        assert body["generationConfig"]["responseMimeType"] == "application/json"
        return answer([{"text": '{"tasks": []}'}])

    result = generate(provider(handler), [Message("user", "plan")], schema={"type": "object"})
    assert result.structured == {"tasks": []}


def test_invalid_json_in_structured_mode_is_a_provider_error():
    with pytest.raises(ProviderError):
        generate(
            provider(lambda _: answer([{"text": "not json"}])),
            [Message("user", "plan")],
            schema={"type": "object"},
        )


def test_tools_and_schema_together_are_refused():
    with pytest.raises(ProviderError):
        generate(
            provider(lambda _: answer([{"text": "x"}])),
            [Message("user", "x")],
            tools=[TOOL],
            schema={"type": "object"},
        )


def test_rate_limit_says_limit_reached():
    with pytest.raises(ProviderError, match="AI limit reached"):
        generate(provider(lambda _: httpx.Response(429, json={})), [Message("user", "x")])


def test_server_error_never_leaks_the_key():
    def handler(request):
        return httpx.Response(400, json={"error": {"message": "API key not valid"}})

    with pytest.raises(ProviderError) as info:
        generate(provider(handler), [Message("user", "x")])
    assert "secret-key-123" not in str(info.value)
    assert "400" in str(info.value)


def test_network_failure_is_a_provider_error():
    def handler(request):
        raise httpx.ConnectError("boom", request=request)

    with pytest.raises(ProviderError, match="ConnectError"):
        generate(provider(handler), [Message("user", "x")])


def test_blocked_prompt_is_a_provider_error():
    def handler(request):
        return httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}})

    with pytest.raises(ProviderError, match="SAFETY"):
        generate(provider(handler), [Message("user", "x")])


def test_registry_returns_gemini_with_a_key_and_none_without(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    assert isinstance(providers.provider_from_env(), GeminiProvider)
    monkeypatch.delenv("GEMINI_API_KEY")
    assert providers.provider_from_env() is None


def test_thought_signature_round_trips_and_nullable_types_are_converted():
    seen = {}

    def first(request):
        seen["first"] = json.loads(request.content)
        return answer(
            [{"functionCall": {"name": "get_brief", "args": {}}, "thoughtSignature": "sig-1"}]
        )

    nullable = ToolSpec(
        "get_brief",
        "The event facts.",
        {"type": "object", "properties": {"n": {"type": ["integer", "null"]}}},
    )
    call = generate(provider(first), [Message("user", "go")], tools=[nullable]).tool_calls[0]
    assert call.signature == "sig-1"
    declared = seen["first"]["tools"][0]["functionDeclarations"][0]["parameters"]
    assert declared["properties"]["n"] == {"type": "integer", "nullable": True}

    def second(request):
        seen["second"] = json.loads(request.content)
        return answer([{"text": "done"}])

    history = [
        Message("user", "go"),
        Message("tool", "{}", name=call.name, arguments=call.arguments, signature=call.signature),
    ]
    generate(provider(second), history, tools=[nullable])
    assert seen["second"]["contents"][1]["parts"][0]["thoughtSignature"] == "sig-1"


def test_consecutive_tool_results_replay_as_one_step():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return answer([{"text": "done"}])

    history = [
        Message("user", "go"),
        Message("tool", "{}", name="a", arguments={}, signature="sig-a"),
        Message("tool", "{}", name="b", arguments={}),
    ]
    generate(provider(handler), history, tools=[TOOL])
    contents = seen["body"]["contents"]
    assert [c["role"] for c in contents] == ["user", "model", "user"]
    calls = contents[1]["parts"]
    assert [p["functionCall"]["name"] for p in calls] == ["a", "b"]
    assert calls[0]["thoughtSignature"] == "sig-a" and "thoughtSignature" not in calls[1]
    assert len(contents[2]["parts"]) == 2


def test_a_field_named_like_a_schema_keyword_is_kept() -> None:
    from ai.gemini import _clean_schema

    schema = {
        "type": "object",
        "title": "dropped",
        "properties": {"title": {"type": "string", "default": "x"}, "n": {"type": "integer"}},
        "required": ["title"],
    }
    assert _clean_schema(schema) == {
        "type": "object",
        "properties": {"title": {"type": "string"}, "n": {"type": "integer"}},
        "required": ["title"],
    }
