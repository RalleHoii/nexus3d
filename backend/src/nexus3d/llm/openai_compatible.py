"""Adapter for OpenAI-compatible chat completion APIs (Ollama, LM Studio, vLLM,
llama.cpp and hosted providers), ADR 0005.

Plain HTTP: the subset of the API these servers share (``/chat/completions`` with
function tools) is small, and a provider SDK would tie local setups to one vendor.
Structured output support varies between servers, so the final answer is requested
as JSON in the prompt; only if it does not parse is one retry made with
``response_format`` and tools switched off.
"""

import json
import logging
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import urlsplit

import httpx2

from nexus3d.llm import (
    Conversation,
    Disclosure,
    LLMError,
    LLMFailure,
    ToolCall,
    ToolResult,
    ToolSpec,
    Turn,
    Usage,
    parse_json_object,
)

log = logging.getLogger(__name__)


_LOOPBACK = ("127.0.0.1", "::1", "localhost")
ZDR_HOSTS = frozenset({"openrouter.ai"})
"""Hosts that understand ``provider.zdr``: route only to endpoints without data
retention (OpenRouter, ADR 0019). Other servers could reject the unknown field."""


def validate_base_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("base URL must be an http(s) URL")
    if parts.username or parts.password:
        raise ValueError("put credentials in the API key setting, not in the URL")
    if parts.query or parts.fragment:
        raise ValueError("base URL must not have a query or fragment")
    return url.rstrip("/")


def _int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _arguments(raw: Any) -> dict[str, Any]:
    """Tool arguments: a JSON string per the API, but some servers send an object."""
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            value = json.loads(raw or "{}")
        except ValueError:
            return {}
        return value if isinstance(value, dict) else {}
    return {}


class OpenAICompatibleProvider:
    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str | None = None,
        *,
        max_output_tokens: int = 16000,
        timeout_seconds: float = 120,
        http_client: httpx2.AsyncClient | None = None,
        require_zdr: bool = False,
    ) -> None:
        self._base_url = validate_base_url(base_url)
        host = urlsplit(self._base_url).hostname
        if require_zdr and host not in ZDR_HOSTS:
            raise ValueError("zero data retention can only be required from OpenRouter")
        self._zdr = require_zdr
        if api_key and urlsplit(self._base_url).scheme == "http" and host not in _LOOPBACK:
            log.warning("the LLM API key is sent over plain HTTP to %s", host)
        self._model = model
        self._max_tokens = max_output_tokens
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = http_client or httpx2.AsyncClient(timeout=timeout_seconds)
        self._headers = headers

    @property
    def disclosure(self) -> Disclosure:
        return Disclosure(
            provider="openai-compatible",
            model=self._model,
            endpoint=urlsplit(self._base_url).netloc,
            zero_retention=self._zdr,
        )

    def start(
        self, system: str, tools: Sequence[ToolSpec], output_schema: Mapping[str, Any]
    ) -> Conversation:
        return _ChatConversation(self, system, tools, output_schema)

    async def complete(self, body: dict[str, Any]) -> dict[str, Any]:
        try:
            response = await self._client.post(
                f"{self._base_url}/chat/completions", json=body, headers=self._headers
            )
        except httpx2.TimeoutException:
            raise LLMError(LLMFailure.TIMEOUT) from None
        except httpx2.HTTPError as exc:
            log.warning("chat completion request failed: %s", type(exc).__name__)
            raise LLMError(LLMFailure.UNAVAILABLE) from None
        if response.status_code in (401, 403):
            raise LLMError(LLMFailure.AUTH)
        if response.status_code == 429:
            raise LLMError(LLMFailure.RATE_LIMITED)
        if response.status_code >= 500:
            raise LLMError(LLMFailure.UNAVAILABLE)
        if response.status_code >= 400:
            log.warning("chat completion rejected: HTTP %d", response.status_code)
            raise LLMError(LLMFailure.BAD_REQUEST)
        try:
            data = response.json()
        except ValueError:
            raise LLMError(LLMFailure.INVALID_OUTPUT) from None
        if not isinstance(data, dict):
            raise LLMError(LLMFailure.INVALID_OUTPUT)
        return data


def _usage(data: Mapping[str, Any]) -> Usage:
    raw = data.get("usage")
    if not isinstance(raw, dict):
        return Usage()
    return Usage(
        input_tokens=_int(raw.get("prompt_tokens")),
        output_tokens=_int(raw.get("completion_tokens")),
    )


class _ChatConversation:
    def __init__(
        self,
        provider: OpenAICompatibleProvider,
        system: str,
        tools: Sequence[ToolSpec],
        output_schema: Mapping[str, Any],
    ) -> None:
        self._p = provider
        self._schema = dict(output_schema)
        self._tools = [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": dict(t.parameters),
                },
            }
            for t in tools
        ]
        self._messages: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": system
                + "\n\nWhen you are done, answer with only a JSON object matching this "
                "schema, without any other text:\n" + json.dumps(self._schema, sort_keys=True),
            }
        ]

    async def _request(self, *, structured: bool) -> tuple[dict[str, Any], Usage, str]:
        body: dict[str, Any] = {
            "model": self._p._model,
            "messages": self._messages,
            "max_tokens": self._p._max_tokens,
        }
        if self._p._zdr:
            body["provider"] = {"zdr": True}
        if structured:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "report", "schema": self._schema, "strict": True},
            }
        elif self._tools:
            body["tools"] = self._tools
        data = await self._p.complete(body)
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise LLMError(LLMFailure.INVALID_OUTPUT)
        choice = choices[0]
        usage, model = _usage(data), str(data.get("model") or self._p._model)
        if choice.get("finish_reason") == "length":
            raise LLMError(LLMFailure.TRUNCATED, usage, model)
        if choice.get("finish_reason") == "content_filter":
            raise LLMError(LLMFailure.REFUSED, usage, model)
        message = choice.get("message")
        if not isinstance(message, dict):
            raise LLMError(LLMFailure.INVALID_OUTPUT, usage, model)
        return message, usage, model

    async def send(self, *, text: str | None = None, results: Sequence[ToolResult] = ()) -> Turn:
        for r in results:
            reply = f"ERROR: {r.content}" if r.is_error else r.content
            self._messages.append({"role": "tool", "tool_call_id": r.call_id, "content": reply})
        if text is not None:
            self._messages.append({"role": "user", "content": text})

        message, usage, model = await self._request(structured=False)
        raw_calls = message.get("tool_calls") or []
        calls: list[ToolCall] = []
        for raw in raw_calls if isinstance(raw_calls, list) else []:
            fn = raw.get("function") if isinstance(raw, dict) else None
            if not isinstance(fn, dict):
                continue
            calls.append(
                ToolCall(
                    id=str(raw.get("id") or f"call_{len(calls)}"),
                    name=str(fn.get("name") or ""),
                    arguments=_arguments(fn.get("arguments")),
                )
            )
        # Echo back only the normalised calls, so every call has a matching tool message.
        echoed = [
            {
                "id": c.id,
                "type": "function",
                "function": {"name": c.name, "arguments": json.dumps(dict(c.arguments))},
            }
            for c in calls
        ]
        content = message.get("content")
        self._messages.append(
            {
                "role": "assistant",
                "content": content if isinstance(content, str) else None,
                **({"tool_calls": echoed} if calls else {}),
            }
        )
        if calls:
            return Turn(tool_calls=calls, usage=usage, model=model)

        answer = message.get("content")
        try:
            parse_json_object(answer if isinstance(answer, str) else None)
            return Turn(text=str(answer), usage=usage, model=model)
        except LLMError:
            pass
        # One retry with structured output, tools off.
        self._messages.append(
            {"role": "user", "content": "Answer with only the JSON object described above."}
        )
        try:
            message, retry_usage, model = await self._request(structured=True)
        except LLMError as exc:
            raise LLMError(exc.failure, usage + exc.usage, exc.model or model) from None
        final = message.get("content")
        return Turn(
            text=final if isinstance(final, str) else None, usage=usage + retry_usage, model=model
        )
