"""The AI assistant for a request, or a clear refusal (ADR 0026)."""

from fastapi import HTTPException

from nexus3d.api.context import AppContext
from nexus3d.llm import LLMProvider

SWITCHED_OFF = "AI is switched off in this console (Settings → AI)"
NOT_CONFIGURED = "No AI assistant is configured (Settings → AI)"


def require_assistant(context: AppContext) -> LLMProvider:
    if not context.live.ai_enabled:
        raise HTTPException(409, SWITCHED_OFF)
    provider = context.diagnosis.assistant
    if provider is None:
        raise HTTPException(409, NOT_CONFIGURED)
    return provider
