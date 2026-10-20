# 0005: User-selectable LLM providers

Status: accepted (2026-10-20)

## Context

Self-hosters differ: some want the best diagnosis quality, some must keep logs on
their own hardware, some want no AI at all.

## Decision

A provider-neutral adapter interface with three implementations, selected by the
user:

| Provider | Notes |
|---|---|
| `none` | Default. Deterministic baseline report, nothing leaves the host. |
| `anthropic` | Recommended for quality. Official `anthropic` Python SDK, user's API key, model configurable. |
| `openai-compatible` | Local models (Ollama, LM Studio, vLLM, llama.cpp) and other providers; configurable `base_url`, model and key. |

- All tool calls and structured outputs are validated server-side regardless of
  provider.
- If the LLM stage fails or returns unusable output, the run still delivers the
  deterministic baseline report.
- Sending data to an external provider is opt-in; the UI shows what is sent where.
- Token usage (and cost where the provider reports it) is shown per run.

## Consequences

The adapter API must cover the common subset (tool use, structured output,
streaming). Provider-specific features are optional enhancements.
