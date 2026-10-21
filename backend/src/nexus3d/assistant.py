"""Builds the configured AI assistant provider (composition, ADR 0012)."""

from nexus3d.llm import LLMProvider
from nexus3d.llm.anthropic import DEFAULT_MODEL, AnthropicProvider
from nexus3d.llm.openai_compatible import OpenAICompatibleProvider
from nexus3d.settings import Settings


def build_assistant(settings: Settings) -> LLMProvider | None:
    """The configured model provider, or None for rule-based reports only."""
    key = settings.llm_api_key.get_secret_value() if settings.llm_api_key else None
    timeout = min(120.0, settings.llm_max_seconds)
    if settings.llm_provider == "anthropic" and key:
        return AnthropicProvider(
            key,
            settings.llm_model or DEFAULT_MODEL,
            effort=settings.llm_effort,
            max_output_tokens=settings.llm_max_output_tokens,
            timeout_seconds=timeout,
            refusal_fallback=settings.llm_refusal_fallback,
        )
    url, model = settings.llm_base_url, settings.llm_model
    if settings.llm_provider == "openai-compatible" and url and model:
        return OpenAICompatibleProvider(
            url,
            model,
            key,
            max_output_tokens=settings.llm_max_output_tokens,
            timeout_seconds=timeout,
        )
    return None
