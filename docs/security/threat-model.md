# Threat model (v0.1)

Scope: one Nexus3d instance as shipped (container, `docker-compose.yml`), its
connectors, the diagnosis and the optional AI assistant. Decisions referenced:
ADR 0004 (read-only layers), 0010 (authentication), 0011 (tools and diagnosis),
0012 (AI assistant), 0013 (connectors).

## Assets

1. **The infrastructure** Nexus3d reads: it must never be changed through Nexus3d.
2. **Secrets** in that infrastructure (environment variables, keys in logs, URL
   credentials): they must not be collected, stored, shown or sent to a model.
3. **Inventory, evidence and logs** stored in the database: operational details an
   attacker could use.
4. **Accounts and sessions** of the console.
5. **The AI provider key** and the data sent to the provider.

## Actors

- **Operator** (trusted): writes the configuration, runs the container, holds the
  host.
- **Console user** (authenticated, currently every user is an administrator).
- **Network attacker**: reaches the console port (if exposed) or sits between
  Nexus3d and a probed endpoint.
- **Content attacker**: controls text that ends up in logs, names or labels (a form
  field that gets logged, a container name, a website response).
- **The model** (not trusted): its output may be wrong, manipulated by injected
  text, or adversarial.

## Trust boundaries

```
browser ──(session cookie, CSRF)── Nexus3d API ──(GET only)── probes ── endpoints
                                     │
                                     ├──(GET only, POST=0)── socket proxy ── Docker
                                     │
                                     └──(HTTPS, opt-in)── AI provider
```

## Threats and mitigations

| # | Threat | Mitigation | Verified by |
|---|---|---|---|
| T1 | A diagnosis or connector modifies infrastructure | Connector interface has no writes; the Docker client only sends `GET` to list, info, network and log endpoints; probes send `GET` only; the proxy refuses `POST`/`DELETE` (create, stop, kill, remove) | `test_docker_integration` (403 for those writes), `test_docker`/`test_probe` (only `GET` seen) |
| T2 | Tool arguments reach other targets (SSRF, command injection) | Tools take only resource ids in the run's scope and bounded integers; registration refuses other argument types; URLs come only from the operator's file | `test_tools` |
| T3 | Prompt injection makes the model run other tools or claim a cause | Model only proposes calls; registry enforces allowlist, scope, budget and audit; references instead of ids; at most 10 proposals per answer; the citation check removes causes without own evidence and uncited facts; healthy causes cannot be identified | `test_assist`, `test_evaluation` (injection scenarios) |
| T4 | Secrets end up in evidence, the UI or model requests | Docker: no container inspect (no env), command lines and labels dropped; logs and tool results redacted (known secret formats) and truncated; provider errors reduced to codes; keys never logged or returned | `test_docker`, `test_tools` (redaction), `test_assist` (disclosure) |
| T5 | Logs or metadata execute in the browser (XSS) | Untrusted text rendered only as React text (lint rule), evidence as escaped JSON; CSP `script-src 'self'` | web tests, `test_api_inventory` (headers) |
| T6 | Unauthorised access to the console | Sessions with hashed tokens, CSRF token plus origin check, argon2id, sign-in throttling, every route but health and sign-in requires a session; port bound to loopback by default | `test_auth` |
| T7 | Abuse of authenticated features (resource exhaustion) | Run limits (2 running, 10 active), hard budgets per run, SSE stream limits, bounded hashing | `test_diagnosis_service`, `test_auth` |
| T8 | Data sent to an AI provider without consent | Provider `none` by default; disclosure of receiver and data before each run; per-run opt-out; fixed base URL for Anthropic | `test_assist`, `test_llm_adapters` |
| T9 | Tampering with the audit trail through the UI or API | Append-only from the application's view: the API only lists entries (`GET /audit`) | API review (OpenAPI document) |
| T10 | Compromised container gains host access | Non-root user, read-only root filesystem, no capabilities, `no-new-privileges`; no Docker socket in the Nexus3d container | `docker-compose.yml` review |

## Residual risks (accepted for v0.1)

- Redaction is pattern-based; secrets in unknown formats inside log lines can be
  stored and, with the assistant on, sent to the provider.
- Every user is an administrator; there are no roles yet.
- The audit log is append-only for the application, not tamper-proof against
  someone with access to the database file.
- A manipulated model can still write a misleading summary or suggest harmful next
  steps as text; they are labelled as unverified and nothing is executed.
- Probes connect to whatever the declared URLs resolve to; DNS of the operator's
  resolver is trusted.
- **The socket proxy is not read-only for whoever can reach it.** With
  `CONTAINERS=1, POST=0` it still passes `GET` requests for container inspect
  (environment variables), `archive` and `export` (file contents) and the `attach`
  websocket, which can send input to containers started with an open stdin, i.e.
  command execution in such containers. Nexus3d never makes these requests, but an
  attacker who takes over the Nexus3d container could. The compose file keeps the
  proxy on an internal network; a proxy with an exact path allowlist would close
  the gap (open decision for the maintainer).
- No rate limiting in front of authenticated read endpoints; deploy behind a
  reverse proxy when exposed.
