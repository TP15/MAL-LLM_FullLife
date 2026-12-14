"""Provider clients against the real SDKs with a mocked HTTP transport (no network).

These tests check that each SDK accepts the request parameters we send, what the request body on
the wire looks like (structured-output schema, thinking/effort, fallbacks), and that answers and
token usage are parsed correctly.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from mal_copilot.lco.models import StageId
from mal_copilot.llm.base import CallContext

CTX = CallContext(run_id=None, stage=StageId.DSL, purpose="generation")
ANSWER = {"country": "Sweden", "capital": "Stockholm"}


class Capital(BaseModel):
    country: str
    capital: str


class Recorder:
    def __init__(self, respond: Any) -> None:
        self.requests: list[httpx.Request] = []
        self.respond = respond

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.respond(request)

    @property
    def body(self) -> dict[str, Any]:
        return json.loads(self.requests[-1].content)


def _anthropic_sse() -> str:
    text = json.dumps(ANSWER)
    events = [
        (
            "message_start",
            {
                "type": "message_start",
                "message": {
                    "id": "msg_1",
                    "type": "message",
                    "role": "assistant",
                    "model": "claude-opus-5-5",
                    "content": [],
                    "stop_reason": None,
                    "stop_sequence": None,
                    "usage": {
                        "input_tokens": 11,
                        "output_tokens": 1,
                        "cache_read_input_tokens": 4,
                        "cache_creation_input_tokens": 0,
                    },
                },
            },
        ),
        (
            "content_block_start",
            {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        ),
        (
            "content_block_delta",
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}},
        ),
        ("content_block_stop", {"type": "content_block_stop", "index": 0}),
        (
            "message_delta",
            {
                "type": "message_delta",
                "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                "usage": {"output_tokens": 7},
            },
        ),
        ("message_stop", {"type": "message_stop"}),
    ]
    return "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events)


def test_anthropic_wire_format() -> None:
    import anthropic
    import httpx2  # anthropic >= 1.0 uses the httpx2 fork for its HTTP layer

    from mal_copilot.llm.providers.anthropic import AnthropicClient

    sse = _anthropic_sse()
    recorder = Recorder(
        lambda r: httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=sse)
    )

    client = AnthropicClient("claude-opus-5-5", api_key="test", effort="high", refusal_fallback=True)
    transport = httpx2.MockTransport(recorder)
    client._client = anthropic.Anthropic(
        api_key="test", http_client=httpx2.Client(transport=transport), max_retries=0
    )
    result = client.generate_structured(system="sys", prompt="Capital of Sweden?", schema=Capital, ctx=CTX)

    assert result.value == Capital(**ANSWER)
    assert (result.usage.input_tokens, result.usage.output_tokens, result.usage.cached_tokens) == (11, 7, 4)
    body = recorder.body
    assert body["model"] == "claude-opus-5-5" and body["stream"] is True
    assert body["thinking"] == {"type": "adaptive"}
    assert body["output_config"]["effort"] == "high"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["output_config"]["format"]["schema"]["additionalProperties"] is False
    assert body["fallbacks"] == "default" and "temperature" not in body
    assert "server-side-fallback-2026-07-01" in recorder.requests[-1].headers.get("anthropic-beta", "")


def test_anthropic_schema_too_large_falls_back_to_schema_in_prompt() -> None:
    """D-052: a 400 'compiled grammar is too large' repeats the call once with the schema in the prompt."""
    import anthropic
    import httpx2

    from mal_copilot.llm.providers.anthropic import AnthropicClient

    def respond(request: Any) -> Any:
        if "format" in json.loads(request.content)["output_config"]:
            error = {
                "type": "error",
                "error": {"type": "invalid_request_error", "message": "The compiled grammar is too large."},
            }
            return httpx2.Response(400, json=error)
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=_anthropic_sse())

    recorder = Recorder(respond)
    client = AnthropicClient("claude-opus-5-5", api_key="test", refusal_fallback=False)
    client._client = anthropic.Anthropic(
        api_key="test", http_client=httpx2.Client(transport=httpx2.MockTransport(recorder)), max_retries=0
    )
    for _ in range(2):
        result = client.generate_structured(
            system="sys", prompt="Capital of Sweden?", schema=Capital, ctx=CTX
        )
        assert result.value == Capital(**ANSWER)
    # first call: rejected + repeated; second call skips the rejected attempt
    assert len(recorder.requests) == 3
    body = recorder.body
    assert "format" not in body["output_config"]
    assert body["system"].startswith("sys") and '"capital"' in body["system"]


def test_anthropic_other_bad_request_is_not_retried() -> None:
    import anthropic
    import httpx2

    from mal_copilot.llm.providers.anthropic import AnthropicClient

    error = {"type": "error", "error": {"type": "invalid_request_error", "message": "something else"}}
    recorder = Recorder(lambda r: httpx2.Response(400, json=error))
    client = AnthropicClient("claude-opus-5-5", api_key="test", refusal_fallback=False)
    client._client = anthropic.Anthropic(
        api_key="test", http_client=httpx2.Client(transport=httpx2.MockTransport(recorder)), max_retries=0
    )
    with pytest.raises(anthropic.BadRequestError):
        client.generate_structured(system="sys", prompt="q", schema=Capital, ctx=CTX)
    assert len(recorder.requests) == 1


def test_openai_wire_format() -> None:
    import openai

    from mal_copilot.llm.providers.openai import OpenAIClient

    response = {
        "id": "resp_1",
        "object": "response",
        "created_at": 0,
        "model": "gpt-5.5",
        "status": "completed",
        "output": [
            {
                "type": "message",
                "id": "m1",
                "status": "completed",
                "role": "assistant",
                "content": [{"type": "output_text", "text": json.dumps(ANSWER), "annotations": []}],
            }
        ],
        "usage": {
            "input_tokens": 9,
            "output_tokens": 5,
            "total_tokens": 14,
            "input_tokens_details": {"cached_tokens": 2},
            "output_tokens_details": {"reasoning_tokens": 0},
        },
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
    }
    recorder = Recorder(lambda r: httpx.Response(200, json=response))
    client = OpenAIClient("gpt-5.5", api_key="test")
    client._client = openai.OpenAI(
        api_key="test", http_client=httpx.Client(transport=httpx.MockTransport(recorder)), max_retries=0
    )
    result = client.generate_structured(system="sys", prompt="Capital?", schema=Capital, ctx=CTX)

    assert result.value == Capital(**ANSWER)
    assert (result.usage.input_tokens, result.usage.output_tokens, result.usage.cached_tokens) == (9, 5, 2)
    body = recorder.body
    assert recorder.requests[-1].url.path.endswith("/responses")
    assert body["instructions"] == "sys" and body["input"] == "Capital?"
    assert body["text"]["format"]["type"] == "json_schema" and body["text"]["format"]["name"] == "Capital"
    assert body["text"]["format"]["strict"] is True  # structured output enforced (D-067)


class Ttc(BaseModel):
    type: str
    p: float | None  # required but nullable (as in the legacy MAL-LLM schema)
    note: str = "none"  # optional with a default


class Step(BaseModel):
    name: str
    ttc: Ttc | None = None
    tags: list[str] = []


def _openai_response(text: str) -> dict[str, Any]:
    return {
        "id": "resp_1",
        "object": "response",
        "created_at": 0,
        "model": "gpt-5.5",
        "status": "completed",
        "output": [
            {
                "type": "message",
                "id": "m1",
                "status": "completed",
                "role": "assistant",
                "content": [{"type": "output_text", "text": text, "annotations": []}],
            }
        ],
        "usage": {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2},
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
    }


def _openai_client(recorder: Recorder) -> Any:
    import openai

    from mal_copilot.llm.providers.openai import OpenAIClient

    client = OpenAIClient("gpt-5.5", api_key="test")
    client._client = openai.OpenAI(
        api_key="test", http_client=httpx.Client(transport=httpx.MockTransport(recorder)), max_retries=0
    )
    return client


def test_openai_strict_schema_makes_every_property_required_and_drops_the_added_nulls() -> None:
    answer = {"name": "phish", "ttc": {"type": "Exponential", "p": None, "note": None}, "tags": None}
    recorder = Recorder(lambda r: httpx.Response(200, json=_openai_response(json.dumps(answer))))
    result = _openai_client(recorder).generate_structured(system="s", prompt="q", schema=Step, ctx=CTX)

    schema = recorder.body["text"]["format"]["schema"]
    assert schema["required"] == ["name", "ttc", "tags"]
    assert schema["properties"]["tags"]["type"] == ["array", "null"]
    ttc = schema["properties"]["ttc"]
    assert ttc["required"] == ["type", "p", "note"]
    assert ttc["properties"]["note"]["type"] == ["string", "null"]
    # nulls of optional properties are dropped (defaults apply); a required nullable keeps its null
    assert result.value == Step(name="phish", ttc=Ttc(type="Exponential", p=None), tags=[])


def test_openai_falls_back_to_non_strict_when_the_schema_is_rejected() -> None:
    calls: list[bool] = []

    def respond(request: httpx.Request) -> httpx.Response:
        strict = json.loads(request.content)["text"]["format"]["strict"]
        calls.append(strict)
        if strict:
            return httpx.Response(400, json={"error": {"message": "Invalid schema for response_format"}})
        return httpx.Response(200, json=_openai_response(json.dumps(ANSWER)))

    result = _openai_client(Recorder(respond)).generate_structured(
        system="s", prompt="q", schema=Capital, ctx=CTX
    )
    assert calls == [True, False] and result.value == Capital(**ANSWER)


def test_openai_free_form_objects_are_not_strict() -> None:
    from mal_copilot.llm.providers.openai import strict_schema

    assert strict_schema({"type": "object", "properties": {"m": {"type": "object"}}}) is None


def test_gemini_wire_format() -> None:
    from google import genai
    from google.genai import types

    from mal_copilot.llm.providers.gemini import GeminiClient

    response = {
        "candidates": [
            {"content": {"role": "model", "parts": [{"text": json.dumps(ANSWER)}]}, "finishReason": "STOP"}
        ],
        "usageMetadata": {
            "promptTokenCount": 8,
            "candidatesTokenCount": 4,
            "thoughtsTokenCount": 3,
            "cachedContentTokenCount": 1,
        },
        "modelVersion": "gemini-3.1-pro-preview",
    }
    recorder = Recorder(lambda r: httpx.Response(200, json=response))
    client = GeminiClient("gemini-3.1-pro-preview", use_vertex=False, api_key="test")
    client._client = genai.Client(
        api_key="test",
        http_options=types.HttpOptions(httpx_client=httpx.Client(transport=httpx.MockTransport(recorder))),
    )
    result = client.generate_structured(system="sys", prompt="Capital?", schema=Capital, ctx=CTX)

    assert result.value == Capital(**ANSWER)
    assert (result.usage.input_tokens, result.usage.output_tokens, result.usage.cached_tokens) == (8, 7, 1)
    body = recorder.body
    assert ":generateContent" in recorder.requests[-1].url.path
    config = body["generationConfig"]
    assert config["responseMimeType"] == "application/json"
    assert config["responseJsonSchema"]["properties"]["capital"]["type"] == "string"
    assert body["systemInstruction"]["parts"][0]["text"] == "sys"


@pytest.mark.parametrize(("status", "transient"), [(429, True), (503, True), (400, False)])
def test_transient_classification(status: int, transient: bool) -> None:
    import anthropic
    import httpx2
    import openai

    from mal_copilot.llm.providers.anthropic import AnthropicClient
    from mal_copilot.llm.providers.openai import OpenAIClient

    a_response = httpx2.Response(status, request=httpx2.Request("POST", "https://example.invalid"))
    o_response = httpx.Response(status, request=httpx.Request("POST", "https://example.invalid"))
    a_exc = anthropic.APIStatusError("x", response=a_response, body=None)
    o_exc = openai.APIStatusError("x", response=o_response, body=None)
    assert AnthropicClient("m", api_key="k")._is_transient(a_exc) is transient
    assert OpenAIClient("m", api_key="k")._is_transient(o_exc) is transient


def test_gemini_truncated_answer_is_reported() -> None:
    from google import genai
    from google.genai import types

    from mal_copilot.errors import LLMOutputTruncated
    from mal_copilot.llm.providers.gemini import GeminiClient

    response = {
        "candidates": [
            {
                "content": {"role": "model", "parts": [{"text": '{"country": "Swe'}]},
                "finishReason": "MAX_TOKENS",
            }
        ],
        "modelVersion": "gemini-3.1-pro-preview",
    }
    client = GeminiClient("gemini-3.1-pro-preview", use_vertex=False, api_key="test", max_output_tokens=10)
    client._client = genai.Client(
        api_key="test",
        http_options=types.HttpOptions(
            httpx_client=httpx.Client(
                transport=httpx.MockTransport(lambda r: httpx.Response(200, json=response))
            )
        ),
    )
    with pytest.raises(LLMOutputTruncated, match="10 tokens"):
        client.generate_structured(system="sys", prompt="Capital?", schema=Capital, ctx=CTX)
