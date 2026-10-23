# 0019: AI provider presets and OpenRouter's zero data retention

Status: accepted (2026-10-23, proposed 2026-10-21), extends ADR 0005, ADR 0012 and ADR 0015; direction
approved in the phase 2 plan (`docs/phase-2/01-plan.md` §3.8)

ADR 0018 is reserved for the city view (M8b), as named in the phase 2 plan.

## Context

OpenAI, OpenRouter, Gemini and others already work through the `openai-compatible`
adapter with a base URL, but the console called that choice "Local model" and left
the address to the user. Self-hosters want to pick a provider, see where their data
goes and, with OpenRouter, keep it away from providers that store it.

## Decision

1. **Presets in the console**, no new adapters: Anthropic (its own adapter);
   OpenAI, OpenRouter, Google Gemini (OpenAI-compatible endpoint), Mistral; local
   Ollama, LM Studio, vLLM; and "Other OpenAI-compatible server". A preset fills in
   the server address and says where the redacted evidence of an investigation goes
   and whose policy applies. Local presets note that `127.0.0.1` is the container
   itself.
2. **The preset is a label.** `preset` is stored for display only and not exported
   (an older server would refuse the field); the provider, address and model decide
   what happens, and the API key stays bound to provider and address (ADR 0015). The
   console trusts a stored label only where it is true to the address: a hosted
   preset needs its host, a local one a loopback, private or local name; otherwise
   it shows "Other OpenAI-compatible server" and the receiving host.
3. **Zero data retention.** `require_zdr` (console) or `NEXUS3D_LLM_REQUIRE_ZDR`
   (operator) adds `"provider": {"zdr": true}` to every chat request, so OpenRouter
   routes only to endpoints with a zero-retention policy. It is accepted only when
   the address's host is `openrouter.ai` (other servers might reject the unknown
   field) and refused otherwise. The disclosure before a run says so.

## Consequences

- No new data class leaves the host and no new host is contacted unless chosen; the
  addresses are the providers' documented OpenAI-compatible endpoints and can be
  edited.
- What a provider does with the data is stated as "their policy applies", not as a
  promise by Nexus3d. ZDR is OpenRouter's routing rule; Nexus3d cannot verify it.
- Fewer OpenRouter models are available with ZDR; a request without a matching
  endpoint fails like any provider error, and the rule-based report stays.
