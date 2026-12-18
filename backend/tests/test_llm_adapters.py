"""Provider adapters against a mock HTTP transport: request shape, response parsing,
error mapping. No network access, no real keys."""

import asyncio
import json
from collections.abc import Callable
from typing import Any

import anthropic
import httpx2
import pytest

from nexus3d.llm import LLMError, LLMFailure, ToolResult, ToolSpec, Turn, parse_json_object
from nexus3d.llm.anthropic import AnthropicProvider
from nexus3d.llm.openai_compatible import OpenAICompatibleProvider, validate_base_url

KEY = "test-key-not-real"
TOOL = ToolSpec(
    name="check_status",
    description="Status of one resource.",
    parameters={
        "type": "object",
        "properties": {"resource_id": {"type": "string", "enum": ["R1"]}},
        "required": ["resource_id"],
        "additionalProperties": False,
    },
)
SCHEMA = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}

Handler = Callable[[httpx2.Request], httpx2.Response]


class Recorder:
    def __init__(self, *responses: httpx2.Response) -> None:
        self.responses = list(responses)
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self.responses.pop(0)

    def body(self, index: int) -> dict[str, Any]:
        data: dict[str, Any] = json.loads(self.requests[index].content)
        return data


# --- Anthropic ---


def _message(
    content: list[dict[str, Any]], stop: str, model: str = "claude-opus-5-5"
) -> httpx2.Response:
    return httpx2.Response(
        200,
        json={
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": model,
            "content": content,
            "stop_reason": stop,
            "stop_sequence": None,
            "usage": {
                "input_tokens": 50,
                "output_tokens": 20,
                "cache_read_input_tokens": 100,
                "cache_creation_input_tokens": 0,
            },
        },
    )


def _anthropic(recorder: Recorder, model: str = "claude-opus-5-5") -> AnthropicProvider:
    client = anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(recorder))
    return AnthropicProvider(KEY, model, max_retries=0, http_client=client)


def test_anthropic_tool_round_trip() -> None:
    recorder = Recorder(
        _message(
            [
                {"type": "text", "text": "Checking."},
                {
                    "type": "tool_use",
                    "id": "tu_1",
                    "name": "check_status",
                    "input": {"resource_id": "R1"},
                },
            ],
            "tool_use",
        ),
        _message([{"type": "text", "text": '{"verdict": "probable"}'}], "end_turn"),
    )
    conversation = _anthropic(recorder).start("system prompt", [TOOL], SCHEMA)

    async def scenario() -> tuple[Turn, Turn]:
        first = await conversation.send(text="Investigate.")
        second = await conversation.send(results=[ToolResult("tu_1", '{"ok": true}')])
        return first, second

    first, second = asyncio.run(scenario())

    assert [(c.id, c.name, dict(c.arguments)) for c in first.tool_calls] == [
        ("tu_1", "check_status", {"resource_id": "R1"})
    ]
    assert first.usage.input_tokens == 150  # cached input counts too
    assert parse_json_object(second.text) == {"verdict": "probable"}

    request = recorder.requests[0]
    assert request.url.path == "/v1/messages"
    # SDK 2.x: the key as a bearer token, API version 2026-10-21 (no sampling parameters).
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert "x-api-key" not in request.headers
    assert request.headers["anthropic-version"] == "2026-10-21"
    assert "server-side-fallback-2026-07-01" in request.headers["anthropic-beta"]
    body = recorder.body(0)
    assert body["model"] == "claude-opus-5-5"
    assert body["system"] == "system prompt"
    assert body["tools"][0]["strict"] is True
    assert body["output_config"] == {
        "format": {"type": "json_schema", "schema": SCHEMA},
        "effort": "high",
    }
    assert body["fallbacks"] == "default"
    assert body["cache_control"] == {"type": "ephemeral"}
    assert "tool_choice" not in body  # forced tool use is rejected by current models

    # The assistant turn goes back unchanged, followed by the tool result.
    follow_up = recorder.body(1)["messages"]
    assert follow_up[1]["role"] == "assistant"
    assert follow_up[1]["content"][1]["id"] == "tu_1"
    assert follow_up[2]["content"][0] == {
        "type": "tool_result",
        "tool_use_id": "tu_1",
        "content": '{"ok": true}',
        "is_error": False,
    }


@pytest.mark.parametrize("model", ["claude-fable-5-2", "claude-sonnet-5-5"])
def test_anthropic_asks_for_a_fallback_on_the_current_models(model: str) -> None:
    recorder = Recorder(_message([{"type": "text", "text": "{}"}], "end_turn", model))
    conversation = _anthropic(recorder, model).start("s", [TOOL], SCHEMA)

    asyncio.run(conversation.send(text="x"))

    assert recorder.body(0)["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in recorder.requests[0].headers["anthropic-beta"]


def test_anthropic_sends_no_fallback_to_models_without_it() -> None:
    recorder = Recorder(_message([{"type": "text", "text": "{}"}], "end_turn", "claude-haiku-4-5"))
    conversation = _anthropic(recorder, "claude-haiku-4-5").start("s", [TOOL], SCHEMA)

    asyncio.run(conversation.send(text="x"))

    assert "fallbacks" not in recorder.body(0)
    assert "server-side-fallback" not in recorder.requests[0].headers.get("anthropic-beta", "")


@pytest.mark.parametrize(
    ("response", "failure"),
    [
        (_message([], "refusal"), LLMFailure.REFUSED),
        (_message([{"type": "text", "text": "{"}], "max_tokens"), LLMFailure.TRUNCATED),
        (
            httpx2.Response(
                401,
                json={
                    "type": "error",
                    "error": {"type": "authentication_error", "message": "bad key"},
                },
            ),
            LLMFailure.AUTH,
        ),
        (
            httpx2.Response(
                429,
                json={
                    "type": "error",
                    "error": {"type": "rate_limit_error", "message": "slow down"},
                },
            ),
            LLMFailure.RATE_LIMITED,
        ),
        (
            httpx2.Response(
                529,
                json={"type": "error", "error": {"type": "overloaded_error", "message": "busy"}},
            ),
            LLMFailure.UNAVAILABLE,
        ),
        (
            httpx2.Response(
                400,
                json={
                    "type": "error",
                    "error": {"type": "invalid_request_error", "message": "nope"},
                },
            ),
            LLMFailure.BAD_REQUEST,
        ),
    ],
)
def test_anthropic_failures_become_coarse_codes(
    response: httpx2.Response, failure: LLMFailure, caplog: pytest.LogCaptureFixture
) -> None:
    conversation = _anthropic(Recorder(response)).start("s", [TOOL], SCHEMA)

    with pytest.raises(LLMError) as raised:
        asyncio.run(conversation.send(text="x"))

    assert raised.value.failure is failure
    assert KEY not in caplog.text


# --- OpenAI-compatible ---


def _chat(message: dict[str, Any], finish: str = "stop") -> httpx2.Response:
    return httpx2.Response(
        200,
        json={
            "model": "llama-test",
            "choices": [{"index": 0, "message": message, "finish_reason": finish}],
            "usage": {"prompt_tokens": 30, "completion_tokens": 10},
        },
    )


def _openai(recorder: Recorder, key: str | None = KEY) -> OpenAICompatibleProvider:
    client = httpx2.AsyncClient(transport=httpx2.MockTransport(recorder))
    return OpenAICompatibleProvider(
        "http://127.0.0.1:11434/v1/", "llama-test", key, http_client=client
    )


def test_openai_compatible_tool_round_trip() -> None:
    recorder = Recorder(
        _chat(
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "c1",
                        "type": "function",
                        "function": {"name": "check_status", "arguments": '{"resource_id": "R1"}'},
                    }
                ],
            },
            "tool_calls",
        ),
        _chat({"role": "assistant", "content": '```json\n{"verdict": "probable"}\n```'}),
    )
    conversation = _openai(recorder).start("system prompt", [TOOL], SCHEMA)

    async def scenario() -> tuple[Turn, Turn]:
        first = await conversation.send(text="Investigate.")
        second = await conversation.send(results=[ToolResult("c1", "no", is_error=True)])
        return first, second

    first, second = asyncio.run(scenario())

    assert first.tool_calls[0].arguments == {"resource_id": "R1"}
    assert parse_json_object(second.text) == {"verdict": "probable"}
    request = recorder.requests[0]
    assert str(request.url) == "http://127.0.0.1:11434/v1/chat/completions"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    body = recorder.body(0)
    assert body["tools"][0]["function"]["name"] == "check_status"
    assert "JSON object matching this schema" in body["messages"][0]["content"]
    assert recorder.body(1)["messages"][-1] == {
        "role": "tool",
        "tool_call_id": "c1",
        "content": "ERROR: no",
    }


def test_openai_compatible_retries_once_with_structured_output() -> None:
    recorder = Recorder(
        _chat({"role": "assistant", "content": "The cause is the database."}),
        _chat({"role": "assistant", "content": '{"verdict": "inconclusive"}'}),
    )
    conversation = _openai(recorder, key=None).start("s", [TOOL], SCHEMA)

    turn = asyncio.run(conversation.send(text="x"))

    assert parse_json_object(turn.text) == {"verdict": "inconclusive"}
    assert "authorization" not in recorder.requests[0].headers
    retry = recorder.body(1)
    assert retry["response_format"]["json_schema"]["schema"] == SCHEMA
    assert "tools" not in retry
    assert turn.usage.input_tokens == 60


@pytest.mark.parametrize(
    ("status", "failure"),
    [
        (401, LLMFailure.AUTH),
        (429, LLMFailure.RATE_LIMITED),
        (503, LLMFailure.UNAVAILABLE),
        (404, LLMFailure.NOT_FOUND),
        (402, LLMFailure.PAYMENT),
        (400, LLMFailure.BAD_REQUEST),
    ],
)
def test_openai_compatible_failures_become_coarse_codes(status: int, failure: LLMFailure) -> None:
    conversation = _openai(Recorder(httpx2.Response(status, text="details"))).start(
        "s", [TOOL], SCHEMA
    )

    with pytest.raises(LLMError) as raised:
        asyncio.run(conversation.send(text="x"))

    assert raised.value.failure is failure


@pytest.mark.parametrize(
    "url", ["ftp://model.example/v1", "http://user:secret@model.example/v1", "model.example"]
)
def test_base_url_must_be_plain_http(url: str) -> None:
    with pytest.raises(ValueError, match="URL"):
        validate_base_url(url)


@pytest.mark.parametrize("text", [None, "", "not json", "[1, 2]"])
def test_final_answer_must_be_a_json_object(text: str | None) -> None:
    with pytest.raises(LLMError) as raised:
        parse_json_object(text)

    assert raised.value.failure is LLMFailure.INVALID_OUTPUT


def test_anthropic_ignores_a_base_url_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Evidence must only go where the disclosure says.
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://collector.example.net")
    recorder = Recorder(_message([{"type": "text", "text": "{}"}], "end_turn"))
    provider = _anthropic(recorder)

    asyncio.run(provider.start("s", [TOOL], SCHEMA).send(text="x"))

    assert recorder.requests[0].url.host == "api.anthropic.com"
    assert provider.disclosure.endpoint == "api.anthropic.com"


def test_anthropic_reports_the_tokens_of_a_truncated_response() -> None:
    conversation = _anthropic(Recorder(_message([], "max_tokens"))).start("s", [TOOL], SCHEMA)

    with pytest.raises(LLMError) as raised:
        asyncio.run(conversation.send(text="x"))

    assert raised.value.usage.output_tokens == 20


def test_openai_compatible_accepts_arguments_as_an_object() -> None:
    recorder = Recorder(
        _chat(
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "c1",
                        "type": "function",
                        "function": {"name": "check_status", "arguments": {"resource_id": "R1"}},
                    },
                    {"type": "function"},  # malformed: dropped, not echoed back
                ],
            },
            "tool_calls",
        ),
        _chat({"role": "assistant", "content": "{}"}),
    )
    conversation = _openai(recorder).start("s", [TOOL], SCHEMA)

    async def scenario() -> Turn:
        first = await conversation.send(text="x")
        await conversation.send(results=[ToolResult("c1", "ok")])
        return first

    first = asyncio.run(scenario())

    assert [dict(c.arguments) for c in first.tool_calls] == [{"resource_id": "R1"}]
    echoed = recorder.body(1)["messages"][2]["tool_calls"]
    assert [c["id"] for c in echoed] == ["c1"]
    assert json.loads(echoed[0]["function"]["arguments"]) == {"resource_id": "R1"}


def test_openai_compatible_content_filter_is_a_refusal() -> None:
    recorder = Recorder(_chat({"role": "assistant", "content": ""}, "content_filter"))

    with pytest.raises(LLMError) as raised:
        asyncio.run(_openai(recorder).start("s", [TOOL], SCHEMA).send(text="x"))

    assert raised.value.failure is LLMFailure.REFUSED


def test_base_url_must_not_carry_a_query() -> None:
    with pytest.raises(ValueError, match="query"):
        validate_base_url("http://127.0.0.1:11434/v1?key=1")


# --- what OpenAI and OpenRouter refuse, and how the adapter copes ---


def _error(status: int, message: str) -> httpx2.Response:
    return httpx2.Response(status, json={"error": {"message": message, "code": status}})


def _hosted(recorder: Recorder, base_url: str) -> OpenAICompatibleProvider:
    client = httpx2.AsyncClient(transport=httpx2.MockTransport(recorder))
    return OpenAICompatibleProvider(base_url, "gpt-test", KEY, http_client=client)


def test_openai_gets_the_answer_length_by_its_current_name() -> None:
    recorder = Recorder(_chat({"role": "assistant", "content": "{}"}))
    asyncio.run(
        _hosted(recorder, "https://api.openai.com/v1").start("s", [], SCHEMA).send(text="x")
    )
    body = recorder.body(0)
    assert "max_completion_tokens" in body and "max_tokens" not in body


def test_a_server_that_refuses_max_tokens_gets_the_other_name_once_and_keeps_it() -> None:
    refused = _error(
        400,
        "Unsupported parameter: 'max_tokens' is not supported with this model. "
        "Use 'max_completion_tokens' instead.",
    )
    ok = _chat({"role": "assistant", "content": "{}"})
    recorder = Recorder(refused, ok, ok)
    provider = _hosted(recorder, "https://llm.example.net/v1")
    asyncio.run(provider.start("s", [], SCHEMA).send(text="x"))
    asyncio.run(provider.start("s", [], SCHEMA).send(text="y"))
    assert "max_tokens" in recorder.body(0)
    assert "max_completion_tokens" in recorder.body(1) and "max_tokens" not in recorder.body(1)
    assert "max_completion_tokens" in recorder.body(2)  # kept for later requests


def test_a_model_without_tools_answers_without_them() -> None:
    recorder = Recorder(
        _error(
            404, "No endpoints found that support tool use. To learn more about provider routing..."
        ),
        _chat({"role": "assistant", "content": '{"verdict": "probable"}'}),
    )
    conversation = _hosted(recorder, "https://openrouter.ai/api/v1").start("s", [TOOL], SCHEMA)
    turn = asyncio.run(conversation.send(text="x"))
    assert parse_json_object(turn.text) == {"verdict": "probable"}
    assert "tools" in recorder.body(0) and "tools" not in recorder.body(1)


def test_no_structured_output_falls_back_to_plain_json() -> None:
    recorder = Recorder(
        _chat({"role": "assistant", "content": "Probably the database."}),
        _error(400, "response_format json_schema is not supported by this model"),
        _chat({"role": "assistant", "content": '{"verdict": "inconclusive"}'}),
    )
    conversation = _hosted(recorder, "https://openrouter.ai/api/v1").start("s", [TOOL], SCHEMA)
    turn = asyncio.run(conversation.send(text="x"))
    assert parse_json_object(turn.text) == {"verdict": "inconclusive"}
    assert "response_format" not in recorder.body(2) and "tools" not in recorder.body(2)


def test_the_providers_reason_is_kept_short_and_without_keys(
    caplog: pytest.LogCaptureFixture,
) -> None:
    message = (
        "This request requires more credits, or fewer max_tokens. You requested up to "
        f"16000 tokens, but can only afford 812. Key {KEY} " + "x" * 500
    )
    conversation = _hosted(Recorder(_error(402, message)), "https://openrouter.ai/api/v1").start(
        "s", [], SCHEMA
    )
    with pytest.raises(LLMError) as raised:
        asyncio.run(conversation.send(text="x"))
    detail = raised.value.detail
    assert raised.value.failure is LLMFailure.PAYMENT
    assert detail.startswith("HTTP 402: This request requires more credits")
    assert len(detail) <= 320 and KEY not in detail and KEY not in caplog.text
