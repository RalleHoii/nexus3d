# Threat model (v0.1)

Scope: one Nexus3d instance as shipped (container, `docker-compose.yml`), its
connectors, the diagnosis and the optional AI assistant. Decisions referenced:
ADR 0004 (read-only layers), 0010 (authentication), 0011 (tools and diagnosis),
0012 (AI assistant), 0013 (connectors), 0014 (Docker proxy), 0015 (console settings), 0016 (inventory by hand, export and import), 0020 (roles and zone scope), 0021 (two-factor authentication), 0022 (encrypted secrets), 0023 (alerts).

## Assets

1. **The infrastructure** Nexus3d reads: it must never be changed through Nexus3d.
2. **Secrets** in that infrastructure (environment variables, keys in logs, URL
   credentials): they must not be collected, stored, shown or sent to a model.
3. **Inventory, evidence and logs** stored in the database: operational details an
   attacker could use.
4. **Accounts and sessions** of the console.
5. **The AI provider key** and the data sent to the provider.
6. **Second factors** (TOTP secrets, recovery codes, passkeys) and the **secret key**
   that encrypts secrets at rest.

## Actors

- **Operator** (trusted): writes the configuration, runs the container, holds the
  host.
- **Console administrator** (authenticated, role `admin`): declares sources, chooses
  the AI assistant, manages accounts, groups and invitations (ADR 0015, ADR 0020).
- **Operator and viewer** (authenticated, scoped to the zones of their groups):
  operators change the inventory of their zones and start investigations, viewers
  only look. Not trusted beyond their zones (ADR 0020).
- **Invited person**: holds a one-time link until it is used or expires.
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
| T1 | A diagnosis or connector modifies infrastructure | Connector interface has no writes; the Docker client only sends `GET` to list, info, network and log endpoints; probes send `GET` only; the proxy passes only `GET` on the five paths Nexus3d uses (ADR 0014) | `test_docker_integration` (allowlist passes, inspect/archive/export/attach/writes get 403), `test_docker`/`test_probe` (only `GET` seen) |
| T2 | Tool arguments reach other targets (SSRF, command injection) | Tools take only resource ids in the run's scope and bounded integers; registration refuses other argument types; URLs, hosts and ports come only from the operator's file or a console administrator, never from a tool argument | `test_tools` |
| T3 | Prompt injection makes the model run other tools or claim a cause | Model only proposes calls; registry enforces allowlist, scope, budget and audit; references instead of ids; at most 10 proposals per answer; the citation check removes causes without own evidence and uncited facts; healthy causes cannot be identified | `test_assist`, `test_evaluation` (injection scenarios) |
| T4 | Secrets end up in evidence, the UI or model requests | Docker: no container inspect (no env), command lines and labels dropped; logs and tool results redacted (known secret formats) and truncated; provider errors reduced to codes; keys never logged or returned | `test_docker`, `test_tools` (redaction), `test_assist` (disclosure) |
| T5 | Logs or metadata execute in the browser (XSS) | Untrusted text rendered only as React text (lint rule), evidence as escaped JSON; CSP `script-src 'self'` | web tests, `test_api_inventory` (headers) |
| T6 | Unauthorised access to the console | Sessions with hashed tokens, CSRF token plus origin check, argon2id, sign-in throttling, every route but health and sign-in requires a session; port bound to loopback by default; the first account only within 15 minutes of start-up or with the token from the log, never once an account exists (ADR 0015) | `test_auth`, `test_console_settings` |
| T7 | Abuse of authenticated features (resource exhaustion) | Run limits (2 running, 10 active), hard budgets per run, SSE stream limits, bounded hashing | `test_diagnosis_service`, `test_auth` |
| T8 | Data sent to an AI provider without consent | Provider `none` by default; disclosure of receiver and data before each run; per-run opt-out; fixed base URL for Anthropic | `test_assist`, `test_llm_adapters` |
| T9 | Tampering with the audit trail through the UI or API | Append-only from the application's view: the API only lists entries (`GET /audit`) | API review (OpenAPI document) |
| T10 | Compromised container gains host access | Non-root user, read-only root filesystem, no capabilities, `no-new-privileges`; no Docker socket in the Nexus3d container | `docker-compose.yml` review |
| T11 | Console settings widen what Nexus3d reads or leak the provider key | Sources declared in the console pass the same validation as `nexus.yaml` (http(s), no credentials, Docker only through a proxy); operator settings win; settings routes need a session and CSRF token and are audited; the API key is write-only and bound to the provider and address it was entered for; single resources are changed by name only in the console's own sources (names with `.` or `..` parts refused, so a URL cannot reach another one); whole-list saves carry the settings revision and are refused (409) when the settings changed since | `test_console_settings`, `test_manage` |
| T12 | A configuration file to import attacks the server or smuggles in settings | Bounded parser, checked on events before anything is built (1 MiB, depth 12, 100,000 values, one document, no anchors, aliases or tags; only plain decimal numbers, so nothing is slow to convert), read outside the settings lock; bounded integers and text without control characters; the same validation as every source; preview, then applied as a whole or not at all; names of the server's own sources refused; operator-fixed settings untouched; a stored key only kept for the same provider and address; audited | `test_portable`, `test_manual` |
| T13 | Relations, zones or bulk actions made in the console reach further than intended | Relations are data: they start at a resource declared by hand and are stored with it; discovered resources and `nexus.yaml` are never written; no check address can come from a relation (ADR 0017). Zone names travel in the body or query, never in the path. Bulk actions and undo only touch the console's own sources; an undo only restores references to the resources it restored; every change is validated in full before it is stored, so nothing can be stored that the next start would drop; every change is audited | `test_modelling`, `test_modelling_review` |
| T15 | A user reaches beyond its role or sees beyond its zones | Every route declares its minimum role on the server; a test walks every route with every role. Every answer is filtered on the server for a scoped user: topology, resources, relations (hidden ends replaced by the nil id, no name), sources, zones, incidents (titles naming a hidden origin replaced), events and the live stream (per client), investigations (tool scope cut to the visible resources; runs shown only to users whose zones cover the starter's), audit (own entries only), settings (only inventory in scope). The demo simulation is only for users who see everything; what if and rehearsals name only resources in the user's area, and a scoped operator's scenarios only resources of the area (ADR 0028). Every change by an operator is checked once on its result: entries before and after in its zones, references only to resources it sees; refused without names (ADR 0020) | `test_access` (route × role matrix, no hidden name in any answer, stream selector, operator area) |
| T16 | Account takeover through invitations or account management | Invitations: 256-bit one-time token, only its hash stored, 72 hours, role and groups fixed by the admin, look-ups throttled per address; the last active admin cannot be demoted, disabled or deleted; disabling ends the account's sessions; password changes need the current password and end the other sessions; passwords per NIST SP 800-63B; tokens and passwords never logged | `test_access` |
| T17 | A stolen password is enough to sign in | Second factor (ADR 0021): TOTP (each code once, ±1 step), ten one-time recovery codes (digests), passkeys (challenge per session and purpose, used once; origin, relying party, signature and counter verified). After the password, a pending session that can only finish sign-in or sign out (5 minutes); the second factor replaces it with a new token. Attempts throttled per account (5 in 5 minutes, across sign-ins) and audited without codes. Admins can be required to have one (setting or `NEXUS3D_REQUIRE_2FA_ADMINS`); then every route but one's own account answers 403 until it is set up, and the last factor cannot be removed | `test_mfa` (RFC 6238 vectors, replay, throttle, software authenticator for passkeys, cloned counter, other origin and relying party), `e2e/accounts.spec.ts` |
| T18 | Secrets at rest read from a copied database or backup | The AI key and TOTP secrets are sealed with AES-256-GCM, bound to their row by associated data; the key comes from `NEXUS3D_SECRET_KEY(_FILE)` or a generated `secret.key` (0600) next to the database; rotation with `NEXUS3D_SECRET_KEY_OLD` seals everything again at start; a wrong key leaves secrets unreadable (the AI key counts as unset, TOTP refuses) instead of stopping the start; recovery codes are stored as SHA-256 digests (ADR 0022); the automatic database copies (0600) hold the sealed secrets only, never the key | `test_vault`, `test_mfa` (sealed in the database, rotation) |
| T19 | Alerts send data or credentials elsewhere, or are abused to reach hosts | Only administrators create channels and rules. Discord, Slack and Telegram channels send only to their own hosts (exact host, https, no credentials, no redirects); other Slack-compatible hosts only when the operator lists them in `NEXUS3D_ALERT_WEBHOOK_HOSTS`. Channel secrets (webhook URL, bot token, SMTP password) are write-only, sealed (ADR 0022), never returned, logged, audited or exported; delivery errors are stored as codes. No SMTP password without TLS; certificates verified. Messages carry status, names and zones only, never logs; names are plain text with markup and mentions escaped (Discord `allowed_mentions` empty, no link previews; Slack plain text; Telegram without parse mode; e-mail headers without line breaks) | `test_alerts` |
| T20 | Alert floods or missing alerts | One alert per incident, a delay against flapping, repeats only on request and stopped by acknowledging; messages queued in the same transaction as the decision and sent once, three attempts with back-off; silences at most seven days and audited; alerts and silences filtered by the user's area (ADR 0020) | `test_alerts`, `e2e/alerts.spec.ts` (one message per outage and one per end) |
| T21 | A description, a resource name or a zone name makes the AI change the inventory in ways the person did not ask for (prompt injection, OWASP LLM01/LLM06) | Proposals are only proposals (ADR 0024): one model call without tools, a fixed answer schema with four operations and fixed fields; unknown or stray fields refuse the operation. The model gets the description and names, types and zones of what the user sees, as data under opaque refs; never ids, attributes, logs or addresses. The server checks each operation like a click: full validation, the user's area, relations only from and moves only of resources declared by hand in the console, so discovered resources never change; an address becomes a check only if it stands, in ASCII, as a whole word in the person's own description. The preview shows everything, the checked address and every relation included, also what was refused and why; applying needs a click, is one audited change, resolves the model's references as stored with the proposal, must write exactly what the preview showed, happens once and expires after an hour; Undo takes back only what is unchanged since and not needed by anything else. For a scoped user, a validation message that names something outside the area is withheld. Operators only, 30 proposals a day per account, counted before the model is asked; the model's remarks are shown as plain text | `test_proposals`, `test_proposals_review`, `test_proposal_evaluation` (a model that obeys injected text in container and zone names), `e2e/describe.spec.ts`, `make eval-proposals` |
| T22 | A taken-over or malicious console makes an agent change its host or read secrets | The agent knows six read operations and resolves each to exactly one `GET` of the Docker API (`agent/internal/ops`); unknown operations, unknown or extra parameters, ids that are not 12 to 64 hex digits and tails above 500 are refused; inspect (environment variables), `exec`, `attach`, `archive` and `export` are never called; redirects are not followed; answers above 3 MiB are refused; the container runs read-only, without capabilities, as non-root, with the socket mounted read-only (ADR 0025) | `agent/internal/ops` (allowlist, refusals), `agent/internal/agent` (refused operations never reach Docker), `test_agents_api` (the real agent only ever sends GET) |
| T23 | Someone else connects as a server, or replays one | One-time join token (256 bits, an hour, stored as SHA-256, spent on use); the agent's Ed25519 key is made on its host and never leaves it; every connection signs a fresh 32-byte challenge bound to the server id; revoking deletes the key and disconnects at once; `wss://` required, `ws://` only with a switch and only to loopback or private addresses; optional pinning of the console's certificate; browsers (with an Origin) are turned away | `test_agents` (spent, expired, guessed token; bad, other-key or replayed signature; revoked), `test_agents_api`, `agent/cmd` (URL rules, pin) |
| T24 | A server's agent lies about other servers or floods the console | Each agent feeds only its own source, chosen by the console from its key, not by what it sends; messages over 4 MiB close the link; at most 4 requests in flight, 10 s each; 200 agents; state changes merged into one sync a second; a link silent for 45 s is closed; what an agent sends is untrusted data like any connector's; its load figures are taken only as plain non-negative integers, capped, at most 64 containers, two at a time and 15 s a reading, outside the status read, and kept in memory (ADR 0018) | `test_agents` (one source per agent, limits, oversized and silent links), `test_load` |
| T26 | The database copies leak accounts or are used to write or delete elsewhere | Only administrators set and make copies, every change audited; copies are 0600 from their first byte and never offered for download: a copy holds every password hash and stays in its folder; the folder must be absolute, without `..`, not `/`, a folder, writable and listable (probed before it is kept); Nexus3d makes its own folders 0700 (the default one, one it creates) and leaves the permissions of an existing chosen folder alone (no chmod of a share or a system folder); pruning deletes only regular files named `nexus3d-<UTC stamp>.db` and their parts, never a link; one copy of a database at a time, also between the console and `nexus3d backup` (a file lock next to the database), so neither prunes the other's part; the operator can fix the copies with `NEXUS3D_BACKUP_*`, which the console then only shows; a failed copy is audited too | `test_backups_api`, `test_backup`, `test_ops_review` |
| T27 | A question, a container name or a log line steers the assistant chat to read more, reach elsewhere or leak another user's data (OWASP LLM01, LLM06) | The chat has exactly the investigation tools, called only through the tool registry (allowlist, types, budget, redaction, evidence, audit); tool arguments name resources only by a reference of the user's list, which holds only the user's area; at most 300 listed resources, 6 model responses, 8 tool calls and 90 s per question; one question at a time per account, also for concurrent requests; 200 a day, counted before the model is asked in a record that deleting a conversation does not remove; conversations belong to one account (404 for everyone else, administrators included); the answer is fixed JSON, shown as plain text, and only references the answer lists and the user still sees become links; the audit log records cost, never the question; AI can be switched off for the whole console: new work gets no provider, and work under way stops before its next request (ADR 0026); deleting an account removes its chat evidence; when the chat proposes changes, the server builds the proposal from the user's own messages (never the model's words, clicked suggestions or tool output), for the account as it is then, checks it like a click and writes nothing until the person applies it (ADR 0024); proposals shown again hide names outside the current area; residual: injected text can make the chat propose unasked (costs a proposal of the day, writes nothing), and text the user pastes counts as theirs | `test_chat`, `test_chat_review`, `test_chat_create` |
| T28 | Anyone on a LAN fakes devices or hostile names through the agent's discovery, or the console makes the agent scan | The agent sends nothing to the devices: it reads the kernel's neighbour table and interfaces, an operation without parameters; the hub cannot name an address, subnet or interface; the only packets are reverse-DNS questions to the host's resolver (`NEXUS3D_DISCOVERY_NAMES=off` asks none); the report is bounded (32 interfaces, 1024 devices, 8 addresses) and checked again in the console (whole-string formats, addresses inside the host's subnets, no scoped IPv6, no subnet shorter than /8 or /32, host names by pattern, at most 253 characters; a malformed or deeply nested report fails discovery, never the server's sync), shown as plain text, never a tool argument; at most 256 new devices per report and 2048 per server, kept 24 hours, then deleted, not kept as rows; devices have no status, so a fake one raises no alert; any device can be excluded for good; `NEXUS3D_DISCOVERY=off` withdraws the operation on the host whatever the console wants; host networking adds little to an agent that already holds the Docker socket and is opt-out in the snippet; residual: a taken-over agent can claim or hide devices (revoke it) | `agent/internal/discovery`, `agent/internal/agent` (local, no Docker, no parameters), `test_discovery` |
| T29 | A rehearsal is taken for a real outage, hides one, or floods people with alerts | A rehearsal only adds a `simulation` signal flagged simulated: it can make a resource look worse, never better ("healthy" ends the simulated failure, it does not override real signals). Every simulated status, incident and alert is marked (SIM, "[simulated]"), and a banner shows who runs it and until when. Operators only, one at a time, at most 100 resources and an hour, audited, cleared at its end, on Stop and on restart; never sent to connectors or agents. An incident is flagged simulated only while nothing in it really fails, so a rehearsal next to a real outage leaves the outage and its alerts real (ADR 0028) | `test_rehearsal.py`, `test_incidents.py` (real and simulated failures in one incident), `e2e/rehearsal.spec.ts` |
| T30 | The Proxmox token leaks or is used to change things | The token should have only `PVEAuditor`; the connector sends only GET to two fixed paths and follows no redirect; HTTPS only, verified against the system CAs or exactly the pasted CA, never skipped, no proxy from the environment; the secret is sealed at rest (ADR 0022), never returned, logged, audited or exported, bound to the address, token ID and CA it was entered for (dropped when any changes) and removed with its source; only administrators set it (ADR 0031) | `test_proxmox.py` |
| T25 | Monitoring endpoints tell outsiders about the infrastructure | The open health check answers with coarse states only (no names, no counts); metrics, which carry source names and counts, exist only when the operator sets `NEXUS3D_METRICS_TOKEN` and answer only to it as a bearer token (constant-time compare), 404 otherwise | `test_health` |
| T14 | An AI provider preset sends data elsewhere than shown | Presets only fill in fields the user sees and can edit; a stored preset label is shown only where it fits the address, and the receiving host is always shown; the key stays bound to provider and address; zero data retention is only sent to `openrouter.ai` and shown in the disclosure (ADR 0019) | `test_modelling`, `test_llm_adapters` |

## Residual risks (accepted for v0.1)

- Redaction is pattern-based; secrets in unknown formats inside log lines can be
  stored and, with the assistant on, sent to the provider.
- A resource without a zone is visible only to users who see all zones; logs of a
  visible resource may still name other systems (they are its own data).
- An investigation of a scoped user cannot see causes outside its zones; the report
  then has no evidence there instead of naming the hidden resource.
- Throttling (sign-in, second factor, invitations) is in memory per process and per
  client address; a restart resets it.
- Losing every second factor needs another admin or a shell on the host
  (`nexus3d reset-2fa`); whoever has that shell can also read the database.
- The audit log is append-only for the application, not tamper-proof against
  someone with access to the database file.
- A manipulated model can still write a misleading summary or suggest harmful next
  steps as text; they are labelled as unverified and nothing is executed.
- Probes connect to whatever the declared URLs resolve to; DNS of the operator's
  resolver is trusted.
- Whoever takes over the Nexus3d container can read what Nexus3d reads through the
  proxy: container names, images, state, networks and container logs (logs can
  contain secrets in unknown formats). Everything else is refused (ADR 0014).
- No rate limiting in front of authenticated read endpoints; deploy behind a
  reverse proxy when exposed.
- A fresh installation reachable from the internet can be claimed by the first
  visitor within 15 minutes of start-up; preset `NEXUS3D_SETUP_TOKEN` to prevent it
  (ADR 0015).
- With the generated `secret.key` in the same volume as the database, a copy of
  the volume contains both; set `NEXUS3D_SECRET_KEY` outside the volume to separate
  them (ADR 0022).
- Alert messages reach the chat or mail provider the administrator chose, with names,
  statuses and zones of the infrastructure.
- Console administrators can declare TCP checks to any host and port, so Nexus3d can
  be used to see which ports answer on networks it reaches (nothing is sent over such
  a connection; ADR 0016).
- An export describes the infrastructure (names, addresses, ports) without secrets;
  whoever holds it knows the topology.
- With reverse-proxy trust switched on, a client on a private network (directly or
  through the proxy) can choose the address Nexus3d sees for it, and evade sign-in
  throttling per address; the per-username limit remains.
