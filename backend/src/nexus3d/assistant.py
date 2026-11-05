"""Builds the configured AI assistant provider (composition, ADR 0012, ADR 0015)."""

from nexus3d.domain.egress import EgressGuard
from nexus3d.llm import LLMProvider
from nexus3d.llm.anthropic import DEFAULT_MODEL, AnthropicProvider
from nexus3d.llm.openai_compatible import OpenAICompatibleProvider
from nexus3d.net import guarded_client
from nexus3d.preferences.store import AssistantPreference
from nexus3d.settings import Settings


def assistant_pinned(settings: Settings) -> bool:
    """The operator chose the provider through the environment; the console cannot change it."""
    return "llm_provider" in settings.model_fields_set


def build_assistant(
    settings: Settings,
    preference: AssistantPreference | None = None,
    api_key: str | None = None,
    guard: EgressGuard | None = None,
) -> LLMProvider | None:
    """The configured model provider, or None for rule-based reports only. The
    environment wins; otherwise the console's choice (``preference``, ``api_key``)."""
    timeout = min(120.0, settings.llm_max_seconds)
    if assistant_pinned(settings) or preference is None:
        provider, model = settings.llm_provider, settings.llm_model
        url, effort = settings.llm_base_url, settings.llm_effort
        key = settings.llm_api_key.get_secret_value() if settings.llm_api_key else None
        zdr = settings.llm_require_zdr
    else:
        provider, model = preference.provider, preference.model
        url, effort, key = preference.base_url, preference.effort, api_key
        zdr = preference.require_zdr
    if provider == "anthropic" and key:
        return AnthropicProvider(
            key,
            model or DEFAULT_MODEL,
            effort=effort,
            max_output_tokens=settings.llm_max_output_tokens,
            timeout_seconds=timeout,
            refusal_fallback=settings.llm_refusal_fallback,
        )
    if provider == "openai-compatible" and url and model:
        return OpenAICompatibleProvider(
            url,
            model,
            key,
            max_output_tokens=settings.llm_max_output_tokens,
            timeout_seconds=timeout,
            require_zdr=zdr,
            # Its own address (a local model, a gateway): under the egress rules.
            http_client=guarded_client(guard, timeout=timeout) if guard else None,
        )
    return None
