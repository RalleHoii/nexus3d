"""Provider-neutral LLM adapters (none, anthropic, openai-compatible).

Adapters only turn prompts into model output. They never access infrastructure
and never execute anything: a tool call from a model is returned to the caller
as data, and the caller decides (ADR 0012).
"""

import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol


class LLMFailure(StrEnum):
    """Coarse failure codes: safe to store and show, never provider error text."""

    AUTH = "auth"
    RATE_LIMITED = "rate_limited"
    UNAVAILABLE = "unavailable"
    TIMEOUT = "timeout"
    BAD_REQUEST = "bad_request"
    REFUSED = "refused"
    TRUNCATED = "truncated"
    INVALID_OUTPUT = "invalid_output"
    SWITCHED_OFF = "switched_off"
    """AI was switched off in the console while the request was on its way."""


class LLMError(Exception):
    def __init__(self, failure: LLMFailure, usage: "Usage | None" = None, model: str = "") -> None:
        super().__init__(failure.value)
        self.failure = failure
        self.usage = usage or Usage()
        """Tokens billed for the failed response, if any."""
        self.model = model


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    description: str
    parameters: Mapping[str, Any]
    """JSON schema of the arguments (object, all properties required)."""


@dataclass(frozen=True, slots=True)
class ToolCall:
    id: str
    name: str
    arguments: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class ToolResult:
    call_id: str
    content: str
    is_error: bool = False


@dataclass(frozen=True, slots=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            self.input_tokens + other.input_tokens, self.output_tokens + other.output_tokens
        )


@dataclass(frozen=True, slots=True)
class Turn:
    """One model response: tool calls to answer, or the final text."""

    tool_calls: Sequence[ToolCall] = ()
    text: str | None = None
    usage: Usage = field(default_factory=Usage)
    model: str = ""
    """The model that actually answered (may differ after a server-side fallback)."""


class Conversation(Protocol):
    async def send(
        self, *, text: str | None = None, results: Sequence[ToolResult] = ()
    ) -> Turn: ...


@dataclass(frozen=True, slots=True)
class Disclosure:
    """What leaves the host, shown to users before they use the assistant."""

    provider: str
    model: str
    endpoint: str
    """Host the data is sent to, e.g. ``api.anthropic.com``."""
    zero_retention: bool = False
    """Requests ask the provider to route only to endpoints without data retention."""


class LLMProvider(Protocol):
    @property
    def disclosure(self) -> Disclosure: ...

    def start(
        self, system: str, tools: Sequence[ToolSpec], output_schema: Mapping[str, Any]
    ) -> Conversation:
        """A new conversation. The final answer must be JSON matching ``output_schema``."""
        ...


class _GatedConversation:
    def __init__(self, inner: Conversation, open_: Callable[[], bool]) -> None:
        self._inner = inner
        self._open = open_

    async def send(self, *, text: str | None = None, results: Sequence[ToolResult] = ()) -> Turn:
        if not self._open():
            raise LLMError(LLMFailure.SWITCHED_OFF)
        return await self._inner.send(text=text, results=results)


class Gated:
    """A provider that stops sending as soon as ``open_`` says no (ADR 0026): also
    conversations already running, before their next request."""

    def __init__(self, inner: LLMProvider, open_: Callable[[], bool]) -> None:
        self.inner = inner
        self._open = open_

    @property
    def disclosure(self) -> Disclosure:
        return self.inner.disclosure

    def start(
        self, system: str, tools: Sequence[ToolSpec], output_schema: Mapping[str, Any]
    ) -> Conversation:
        if not self._open():
            raise LLMError(LLMFailure.SWITCHED_OFF)
        return _GatedConversation(self.inner.start(system, tools, output_schema), self._open)


_FENCED = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)


def parse_json_object(text: str | None) -> dict[str, Any]:
    """The final answer as a JSON object; tolerates a Markdown code fence (local models)."""
    if not text:
        raise LLMError(LLMFailure.INVALID_OUTPUT)
    match = _FENCED.match(text)
    try:
        value = json.loads(match.group(1) if match else text)
    except (ValueError, RecursionError):  # nested deeper than the parser goes
        raise LLMError(LLMFailure.INVALID_OUTPUT) from None
    if not isinstance(value, dict):
        raise LLMError(LLMFailure.INVALID_OUTPUT)
    return value
