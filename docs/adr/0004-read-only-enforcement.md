# 0004: Read-only enforcement in layers

Status: accepted (2026-10-20)

## Context

Users connect real infrastructure. The diagnosis workflow uses an LLM that reads
untrusted content (logs, labels, metadata). A system-prompt instruction is not a
security boundary.

## Decision

Read-only is enforced by independent layers, each sufficient on its own for its
threat:

1. **Credentials and transport:** connectors use read-only credentials. Docker is
   reached only through a filtering socket proxy that rejects write methods, never
   through the raw socket (raw socket access equals root on the host).
2. **Interface:** the connector interface has no write operations.
3. **Allowlist:** diagnosis can only call tools registered in `nexus3d.tools`. A
   tool is registered only with a test proving it is read-only.
4. **Arguments:** tool arguments are inventory resource IDs within the run's scope
   plus bounded parameters. Never URLs, hostnames, paths, commands or free-form
   queries (prevents SSRF and command injection).
5. **Budgets:** hard upper limits in code for tool calls, run time, result size and
   LLM turns; configuration may lower but not raise them.
6. **Data hygiene:** secret fields (e.g. container `Env`) are dropped in the
   connector; remaining content is redacted and truncated before it becomes
   evidence or reaches an LLM.
7. **Reporting:** every factual statement must cite evidence IDs, validated on the
   server; uncited statements are marked as hypotheses or dropped. Raw evidence is
   always viewable. Untrusted content is never rendered as HTML/Markdown.
8. **Audit:** every tool call produces exactly one audit event.

## Consequences

Prompt injection can at worst mislead a report, which layer 7 makes visible; it
cannot gain capabilities. A future "controlled changes" mode needs its own threat
model and ADR.
