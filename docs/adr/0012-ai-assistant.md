# 0012: AI assistant in investigations

Status: accepted (2026-10-21)

Implements ADR 0005 on top of ADR 0004 and ADR 0011.

## Context

A model can read evidence and reason about causes better than fixed rules, but it
reads untrusted text (logs, names, attributes) and can be wrong, misled or
manipulated. Self-hosters must decide whether their data leaves the host.

## Decision

### Placement

- Off by default (`NEXUS3D_LLM_PROVIDER=none`). Configuring a provider is the
  opt-in; each investigation can still be run without it.
- The assistant is a stage **after** the deterministic baseline, in the same run:
  same scope, same tool budget (20 calls in total), same audit log. It receives
  the baseline evidence and the rule-based pre-assessment, may request more checks
  and writes the report.
- Any failure (provider error, refusal, invalid output, turn or time limit) keeps
  the rule-based report, with the reason shown. Hard limits in code: 8 model
  responses and 240 s per run.

### What the model can do

- It proposes tool calls; it never executes anything. Every call goes through
  `ToolRegistry.call` like a rule-based one: allowlist, typed arguments, scope,
  budget, redaction, evidence, one audit entry, marked `proposed_by: assistant`.
  At most 10 proposals per response are attempted; the rest, and everything
  beyond the budget, are answered as not executed without a call.
- Resources and evidence appear as short references (`R3`, `E7`), not ids. Tool
  schemas only accept the references of the run's scope; unknown references
  reach the registry as invalid and are refused.
- Its report must be JSON matching a fixed schema (structured output where the
  provider supports it). The server maps references back, then runs the citation
  check on it (ADR 0011), tightened for every report: a cause must cite evidence
  about that resource, or it is removed. After that, in a model's report, a top
  cause whose own latest status is healthy cannot be `identified`.
- An unexpected error in the AI stage (a bug, an odd provider response) is
  logged and treated like any other failure: the rule-based report stays.
- Evidence is sent as JSON data, labelled untrusted; the system prompt tells the
  model never to follow instructions in it. That instruction is not the
  protection: the protection is that a manipulated model can only make refused
  calls and write claims the citation check removes or marks as hypotheses.
- Suggested next steps from a model are shown as unverified text.

### Providers

- `anthropic`: official SDK with the base URL fixed to `api.anthropic.com` (the
  SDK would otherwise follow `ANTHROPIC_BASE_URL`); default model
  `claude-opus-5-5`, effort `high`;
  strict tool schemas, structured output, prompt caching; server-side refusal
  fallback (`fallbacks: "default"`) for models that support it, configurable.
- `openai-compatible`: plain HTTP `/chat/completions` with function tools, for
  Ollama, LM Studio, vLLM and similar. The final JSON is requested in the
  prompt; if it does not parse, one retry with `response_format`.
- Provider errors are reduced to coarse codes before they are stored or shown;
  API keys are never logged or returned. Tokens of unusable responses (refused,
  truncated) are still counted.

### Transparency

- `GET /diagnoses/assistant` and the Investigate section show provider, model,
  receiving host and what is sent, before a run.
- A report names its author (`rules` or `provider:model`); a run records turns,
  token usage and the model that answered (it can differ after a fallback).

### Evaluation

- Seven golden fault scenarios with ground truth, two of them with prompt
  injection in logs. `make eval-llm` runs them against the configured provider
  (costs money); `--record` saves the model's turns, which CI replays without
  network access. A recording carries a fingerprint of the prompt, tools and
  schema and is refused when they changed. Only a report the model wrote counts
  as correct; the command fails below the target (all but one scenario).
- Scripted test models check the enforcement (a careful one, one that obeys
  injected instructions, broken and slow ones). They test Nexus3d, not a model.

## Consequences

- Report quality with a model can only be measured with a live run; until a
  recording of a real model is committed, CI covers the enforcement, not the
  model's accuracy.
- Prompts and the opening message are part of the behaviour; changing them
  invalidates recordings.
- Tool budget is shared: a model that wastes calls ends with less evidence, not
  with more access.
