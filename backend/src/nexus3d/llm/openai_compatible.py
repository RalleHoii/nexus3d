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
    provider_detail,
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
        except (ValueError, RecursionError):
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
        # OpenAI's current models refuse ``max_tokens``; most other servers know only it.
        # Whichever a server refuses, the other is tried once and kept.
        self.length_field = "max_completion_tokens" if host == "api.openai.com" else "max_tokens"
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._secret = api_key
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
        status = response.status_code
        if status >= 400:
            detail = _error_message(response, self._secret)
            failure = (
                LLMFailure.AUTH
                if status in (401, 403)
                else LLMFailure.PAYMENT
                if status == 402
                else LLMFailure.NOT_FOUND
                if status == 404
                else LLMFailure.RATE_LIMITED
                if status == 429
                else LLMFailure.UNAVAILABLE
                if status >= 500
                else LLMFailure.BAD_REQUEST
            )
            log.warning("chat completion rejected: HTTP %d: %s", status, detail or "no message")
            raise LLMError(
                failure, detail=f"HTTP {status}: {detail}" if detail else f"HTTP {status}"
            )
        try:
            data = response.json()
        except (ValueError, RecursionError):
            raise LLMError(LLMFailure.INVALID_OUTPUT) from None
        if not isinstance(data, dict):
            raise LLMError(LLMFailure.INVALID_OUTPUT)
        return data


def _error_message(response: httpx2.Response, secret: str | None) -> str:
    """``{"error": {"message": ...}}`` (OpenAI, OpenRouter and most others), else the
    start of the body; bounded and masked."""
    try:
        data = response.json()
    except (ValueError, RecursionError):
        return provider_detail(response.text[:1000], secret=secret)
    error = data.get("error") if isinstance(data, dict) else None
    if isinstance(error, dict):
        message = error.get("message") or error.get("code") or ""
        raw = (
            error.get("metadata", {}).get("raw")
            if isinstance(error.get("metadata"), dict)
            else None
        )
        return provider_detail(f"{message} ({raw})" if raw else message, secret=secret)
    if isinstance(error, str):
        return provider_detail(error, secret=secret)
    return provider_detail(json.dumps(data)[:1000], secret=secret)


def _mentions(exc: LLMError, *words: str) -> bool:
    text = exc.detail.lower()
    return any(w in text for w in words)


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

    def _body(self, *, structured: bool) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self._p._model,
            "messages": self._messages,
            self._p.length_field: self._p._max_tokens,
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
        return body

    async def _complete(self, *, structured: bool) -> dict[str, Any]:
        """One request, adapting once to what the server says it does not take: the
        other name of the answer length, or no tools (the model then answers from what
        it was given; nothing else changes)."""
        try:
            return await self._p.complete(self._body(structured=structured))
        except LLMError as exc:
            if exc.failure is LLMFailure.BAD_REQUEST and _mentions(
                exc, "max_tokens", "max_completion_tokens"
            ):
                self._p.length_field = (
                    "max_tokens"
                    if self._p.length_field == "max_completion_tokens"
                    else "max_completion_tokens"
                )
                log.info("the server wants %s; using it", self._p.length_field)
            elif (
                not structured
                and self._tools
                and exc.failure in (LLMFailure.BAD_REQUEST, LLMFailure.NOT_FOUND)
                and _mentions(exc, "tool", "function")
            ):
                log.info("the model takes no tools; asking without them")
                self._tools = []
            else:
                raise
            return await self._p.complete(self._body(structured=structured))

    async def _request(self, *, structured: bool) -> tuple[dict[str, Any], Usage, str]:
        data = await self._complete(structured=structured)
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
            if exc.failure not in (LLMFailure.BAD_REQUEST, LLMFailure.NOT_FOUND):
                raise LLMError(
                    exc.failure, usage + exc.usage, exc.model or model, detail=exc.detail
                ) from None
            # No structured output there: once more as plain text, without tools.
            self._tools = []
            try:
                message, retry_usage, model = await self._request(structured=False)
            except LLMError as again:
                raise LLMError(
                    again.failure, usage + again.usage, again.model or model, detail=again.detail
                ) from None
        final = message.get("content")
        return Turn(
            text=final if isinstance(final, str) else None, usage=usage + retry_usage, model=model
        )
