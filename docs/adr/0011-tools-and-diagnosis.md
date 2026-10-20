# 0011: Read-only tools, evidence and the deterministic diagnosis

Status: accepted (2026-10-20)

Implements layers 3–8 of ADR 0004.

## Context

The diagnosis must establish causes from evidence, not from the topology
heuristic of ADR 0009, and must stay read-only whoever plans the checks: the
built-in rules now, a language model in M5. A model is not trusted; the
boundary has to be in code that a model cannot talk its way around.

## Decision

### Tools

- Diagnosis reaches infrastructure only through `ToolRegistry.call`
  (enforced by import contracts). Tools reach connectors only through the
  `SourceGateway` protocol, which offers reads only.
- Four built-in tools: `check_status`, `list_dependencies`, `read_logs`,
  `recent_changes`. A tool declares its arguments as a Pydantic model whose
  fields may only be UUIDs, bounded integers, booleans or enums; the
  registry refuses to register any other field type. No URLs, hosts, paths,
  commands or queries can be expressed.
- Every call is checked against the run's **scope** (the target plus its
  dependencies up to depth 4, at most 40 resources) and its **budget**. Hard
  limits in code: 20 calls, 90 s per run, 10 s per call, 32 KiB per result;
  configuration may lower them, never raise them.
- Results are **redacted** (private keys, URL credentials, bearer tokens,
  `password=`-style pairs, well-known token formats) and **truncated** before
  they are stored. Each successful call becomes immutable **evidence** with a
  SHA-256 of its content, the source, observation and collection time.
- Every attempt, including refused, failed and cancelled ones, writes exactly
  one tool call row and one audit entry, in the same transaction. Database
  work runs in worker threads, so the per-call limit applies to it and the
  event loop stays responsive.
- When a result is too large, time-ordered lists (log lines, changes) lose
  their oldest entries first, other lists their last.

### Diagnosis

- A run targets a resource or an incident and moves
  `queued → running → succeeded | failed | cancelled`. At most two run at a
  time and ten are queued or running; further requests get HTTP 429. A queued
  run is cancelled at once, a running one before its next check. The end
  state is always written, also when a step fails or the server shuts down
  (`failed`, reason `interrupted`); runs left active by a crashed process are
  marked failed at start.
- Baseline plan (no LLM): dependencies of the target, status of the target
  and of every dependency that does not look healthy, then logs and recent
  changes of the three most likely causes.
- A failing resource without a failing dependency is a candidate cause.
  Candidates are ranked by severity, by how many other failures they explain
  and by corroborating evidence (error logs, a recent change). The verdict is
  `identified` only if one candidate is ahead, corroborated and explains every
  failure; `probable` if it is ahead or tied; `inconclusive` if there is no
  candidate. If the target itself is not failing, the report says so and
  names no cause, even when some of its dependencies fail.
- The **report** separates facts from hypotheses and lists causes,
  uncertainties, missing data, suggested next steps (never executed) and every
  check made. A server-side **citation check** runs on every report: facts
  without valid evidence become hypotheses, unknown evidence IDs are dropped,
  `identified` needs a cited cause. Its corrections are part of the report.
- The UI shows raw evidence on demand, as escaped text, never as HTML.

## Consequences

- An LLM planner (M5) plugs in by proposing tool calls and a draft report;
  scope, budget, redaction, audit and the citation check apply unchanged.
- Redaction is pattern-based and cannot catch every secret; connectors must
  still drop known secret fields at the source (ADR 0004 layer 6).
- Evidence and tool call rows grow with every run; retention is open.
