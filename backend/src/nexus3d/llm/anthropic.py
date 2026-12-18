"""Anthropic adapter, using the official SDK (ADR 0005, ADR 0012)."""

import logging
from collections.abc import Mapping, Sequence
from typing import Any, Literal

import anthropic
import httpx2

from nexus3d.llm import (
    Conversation,
    Disclosure,
    LLMError,
    LLMFailure,
    ToolResult,
    ToolSpec,
    Turn,
    Usage,
    provider_detail,
)
from nexus3d.llm import ToolCall as Call

log = logging.getLogger(__name__)

DEFAULT_MODEL = "claude-opus-5-5"
ENDPOINT = "api.anthropic.com"
# Models that accept server-side refusal fallbacks (`fallbacks: "default"`): a request
# declined by a safety classifier is retried on Anthropic's recommended model instead of
# failing the AI stage. Other models are sent without it.
_FALLBACK_MODELS = frozenset(
    {
        "claude-fable-5-2",
        "claude-fable-5-1",
        "claude-opus-5-5",
        "claude-opus-5",
        "claude-sonnet-5-5",
    }
)
_FALLBACK_BETA = "server-side-fallback-2026-07-01"

Effort = Literal["low", "medium", "high", "xhigh", "max"]


def _failure(exc: anthropic.APIError) -> LLMFailure:
    """Map SDK errors to coarse codes. Provider error text is logged, never stored."""
    if isinstance(exc, anthropic.AuthenticationError | anthropic.PermissionDeniedError):
        return LLMFailure.AUTH
    if isinstance(exc, anthropic.NotFoundError):
        return LLMFailure.NOT_FOUND
    if isinstance(exc, anthropic.APIStatusError) and exc.status_code == 402:
        return LLMFailure.PAYMENT
    if isinstance(exc, anthropic.RateLimitError):
        return LLMFailure.RATE_LIMITED
    if isinstance(exc, anthropic.APITimeoutError):
        return LLMFailure.TIMEOUT
    if isinstance(exc, anthropic.APIConnectionError):
        return LLMFailure.UNAVAILABLE
    if isinstance(exc, anthropic.APIStatusError) and exc.status_code >= 500:
        return LLMFailure.UNAVAILABLE
    return LLMFailure.BAD_REQUEST


class AnthropicProvider:
    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        *,
        effort: Effort | None = "high",
        max_output_tokens: int = 16000,
        timeout_seconds: float = 120,
        refusal_fallback: bool = True,
        max_retries: int = 2,
        http_client: httpx2.AsyncClient | None = None,
    ) -> None:
        # Explicit base URL: the SDK would otherwise honour ANTHROPIC_BASE_URL, and
        # evidence could go to a host the disclosure does not name.
        self._client = anthropic.AsyncAnthropic(
            api_key=api_key,
            base_url=f"https://{ENDPOINT}",
            timeout=timeout_seconds,
            max_retries=max_retries,
            http_client=http_client,
        )
        self._secret = api_key
        self._model = model
        self._effort = effort
        self._max_tokens = max_output_tokens
        self._fallback = refusal_fallback and model in _FALLBACK_MODELS

    @property
    def disclosure(self) -> Disclosure:
        return Disclosure(
            provider="anthropic", model=self._model, endpoint=self._client.base_url.host
        )

    def start(
        self, system: str, tools: Sequence[ToolSpec], output_schema: Mapping[str, Any]
    ) -> Conversation:
        return _AnthropicConversation(self, system, tools, output_schema)


class _AnthropicConversation:
    def __init__(
        self,
        provider: AnthropicProvider,
        system: str,
        tools: Sequence[ToolSpec],
        output_schema: Mapping[str, Any],
    ) -> None:
        self._p = provider
        self._system = system
        self._tools: list[Any] = [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": dict(t.parameters),
                "strict": True,
            }
            for t in tools
        ]
        self._output_config: Any = {
            "format": {"type": "json_schema", "schema": dict(output_schema)}
        }
        if provider._effort is not None:
            self._output_config["effort"] = provider._effort
        # Full native history: assistant content (including thinking blocks) is sent
        # back unchanged, as the API requires.
        self._messages: list[Any] = []

    async def send(self, *, text: str | None = None, results: Sequence[ToolResult] = ()) -> Turn:
        content: list[dict[str, Any]] = [
            {
                "type": "tool_result",
                "tool_use_id": r.call_id,
                "content": r.content,
                "is_error": r.is_error,
            }
            for r in results
        ]
        if text is not None:
            content.append({"type": "text", "text": text})
        self._messages.append({"role": "user", "content": content})

        fallback = self._p._fallback
        try:
            response = await self._p._client.beta.messages.create(
                model=self._p._model,
                max_tokens=self._p._max_tokens,
                system=self._system,
                tools=self._tools,
                messages=self._messages,
                output_config=self._output_config,
                cache_control={"type": "ephemeral"},
                betas=[_FALLBACK_BETA] if fallback else anthropic.omit,
                fallbacks="default" if fallback else anthropic.omit,
            )
        except anthropic.APIError as exc:
            status = getattr(exc, "status_code", None)
            message = provider_detail(getattr(exc, "message", ""), secret=self._p._secret)
            detail = f"HTTP {status}: {message}" if status else message
            log.warning("anthropic request failed: %s: %s", type(exc).__name__, detail)
            raise LLMError(_failure(exc), detail=detail) from None

        u = response.usage
        usage = Usage(
            input_tokens=u.input_tokens
            + (u.cache_read_input_tokens or 0)
            + (u.cache_creation_input_tokens or 0),
            output_tokens=u.output_tokens,
        )
        if response.stop_reason == "refusal":
            raise LLMError(LLMFailure.REFUSED, usage, response.model)
        if response.stop_reason in ("max_tokens", "model_context_window_exceeded"):
            raise LLMError(LLMFailure.TRUNCATED, usage, response.model)
        self._messages.append({"role": "assistant", "content": response.content})

        calls = [
            Call(id=b.id, name=b.name, arguments=b.input if isinstance(b.input, dict) else {})
            for b in response.content
            if b.type == "tool_use"
        ]
        if calls:
            return Turn(tool_calls=calls, usage=usage, model=response.model)
        final = "".join(b.text for b in response.content if b.type == "text")
        return Turn(text=final, usage=usage, model=response.model)
