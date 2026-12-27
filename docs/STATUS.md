# Status

_Last updated: 2026-12-27_

**Next:** [`docs/release/v1-checklist.md`](release/v1-checklist.md), every open point on
the way to v1.0; start at its first unticked item.

## Done

### M0 Foundation

- Phase 0 analysis, plan and master prompt v2 (`docs/phase-0/`), decisions recorded.
- Apache-2.0 license, README, CONTRIBUTING (DCO), SECURITY, CODE_OF_CONDUCT, AGENTS.md.
- Backend and frontend skeletons, `make setup | dev | check`, GitHub Actions CI (backend, web,
  API contract, gitleaks).
- ADRs 0001–0007 (0007: design system based on the maintainer's visual language).

### M1 Domain model, mock connector, API v1

- Domain vocabulary (`nexus3d.domain`), UUIDv7 ids, injectable clock.
- SQLite (WAL) via SQLAlchemy 2 + Alembic; foreign keys are disabled during migrations so
  table rebuilds cannot cascade-delete data.
- Read-only connector interface with capability declaration; only declared capabilities are
  called. Mock connector with a fictional 25-resource demo scenario (3 zones).
- Inventory sync: stable ids, removal tracking, unreported signals dropped, resources of
  unconfigured sources retired, connector output validated before writing, 60 s time limit
  per source, failures stored as coarse error codes only (details in server logs).
- Staleness: observations older than their TTL are served as `unknown`/`stale`; observations
  from the future are clamped to the collection time.
- API v1: `/sources`, `/resources` (type/status/zone filters, cursor pagination),
  `/resources/{id}`, `/relations`, `/topology`; RFC 9457 problem details everywhere.
- OpenAPI document (`backend/openapi.json`) and generated TS types (`web/src/api/schema.ts`),
  checked in CI (`make check-api`).
- Independent review by a subagent; all must-fix findings addressed with tests (43 tests).

### M2 Console, 2D list, 3D topology

- Console shell (ADR 0007 design): header with source sync status, view switch
  (Topology / List), search plus status and type filters, resource list sorted by
  urgency, detail panel (signals with staleness, relations, attributes, identity).
- 3D topology (ADR 0008): deterministic zone/layer layout, shape per type, status by
  colour and material, dependency edges with highlight for the selection, camera fit,
  own DOM label layer, rendering on demand, lazy-loaded bundle.
- Selection is shared between 3D, list and detail panel; clicking empty space clears it.
- No-WebGL fallback to the list view.
- Untrusted data is never rendered as HTML (lint rule + test).
- Truncated topologies are announced; a selection whose resource disappears is dropped;
  Escape closes the detail panel and focus returns to the list.
- Tests: 23 unit/component tests (Vitest), 8 end-to-end tests (Playwright, software
  WebGL, real clicks into the scene, pixel check that filtering dims the 3D view, no
  console errors); CI job `e2e` uploads the report with screenshots.
- Independent review by a subagent; all findings addressed.
- Performance harness `/?perf=N` (dev only). The 300-resource target is not yet
  verified on a GPU (see ADR 0008).

### M3 Incidents, timeline, failure simulation

- Status changes become timeline events; failing resources are grouped into incidents
  by transitive dependency and failure time, with a suspected origin (topology
  heuristic, labelled as such) and the possibly impacted blast radius (ADR 0009).
- Live updates via Server-Sent Events; the UI refreshes without reload (measured: the
  incident appears about 0.3 s after starting a fault; criterion ≤ 3 s, E2E-tested).
- Fault simulation for the demo mock only: five scenarios with ground-truth origin;
  every scenario's suspected origin matches its ground truth (tested). Simulated data
  is flagged and announced by a banner.
- UI: open incidents list, incident panel (failing resources, suspected origin,
  possibly impacted, events), 3D focus on the incident path, timeline with local times
  (time zone tested), simulation menu.
- Independent review by a subagent: grouping rebuilt (one group per origin, no merges),
  simulated data flagged down to signals, monotonic event order, pruning, SSE limits.
- Tests: 73 backend, 32 frontend, 11 end-to-end.

### M4 Diagnosis without LLM, audit log, authentication

- Authentication (ADR 0010): local accounts with argon2id, one-time setup token for the
  first account, session cookie with only its hash stored, per-session CSRF token plus
  origin check, sign-in throttling. Everything except health and sign-in requires a
  session. Sign-in screen in the UI.
- Append-only audit log of sign-ins, simulation changes, investigations and every tool
  call; audit view in the console.
- Read-only tool registry (ADR 0011): four typed tools, arguments restricted to ids and
  bounded values, per-run scope and hard budgets, redaction and truncation, immutable
  hashed evidence, exactly one audit entry per attempt.
- Deterministic diagnosis: plan, candidate ranking, verdict (identified / probable /
  inconclusive), report with facts vs. hypotheses and a server-side citation check. Runs
  are cancellable, capped (2 running, 10 active) and recovered after a restart.
- UI: "Investigate" in the resource and incident panels with recent runs, investigation
  panel with verdict, causes, findings and evidence chips, evidence dialog showing the raw
  content as escaped text, 3D focus on affected resources and causes.
- Acceptance: for all five fault scenarios the top cause matches the ground truth; a
  healthy resource yields an honest "no failure found".
- Independent review by a subagent: sign-in throttle made race-free (plus a per-address
  limit and bounded password hashing), setup no longer floods the audit log, redaction
  covers prefixed and quoted secret names, a healthy target never gets a cause, run limit
  and cancellation race-free, the end state of a run is always written, cancelled tool calls
  are audited, tool DB work moved off the event loop, truncation keeps the newest log lines,
  Escape in the evidence dialog closes only the dialog. Every API route is now checked for
  authentication by a test.
- CI's secret scan had been failing since M4b on fake credentials in redaction tests;
  fixed (fixtures assembled at runtime, the historical findings ignored by fingerprint).
- Tests: 152 backend, 39 frontend, 15 end-to-end.

### M5 AI assistant (implemented; live evaluation pending)

- Provider adapters (ADR 0005, ADR 0012): `none` (default), `anthropic` (official SDK,
  default model claude-opus-5-5) and `openai-compatible` (local models over plain HTTP).
- AI stage after the rule-based baseline in the same run: same scope, budget, tools and
  audit; references instead of ids; evidence passed as untrusted data; structured report;
  citation check (a cause must cite evidence about itself). Hard limits 8 turns, 240 s.
  Any failure keeps the rule-based report.
- Transparency: what is sent where is shown before a run; per-run opt-out; reports name
  their author; runs record turns, tokens and the answering model.
- Golden scenarios: 7 faults with ground truth, 2 with prompt injection in logs.
  `make eval-llm` (live, costs money) with `--record`; CI replays recordings.
- Independent review by a subagent, all findings addressed: a healthy cause could be
  promoted by putting an uncited cause first (check moved after the citation check);
  unexpected errors in the AI stage lost the rule-based report; the Anthropic SDK
  followed `ANTHROPIC_BASE_URL` past the disclosure; tokens of unusable responses were
  dropped; the evaluation credited the rules' answer to the model and replayed stale
  recordings; model calls were not marked in the audit log; plus adapter robustness.
- Tests: 204 backend (1 skipped: no recording of a real model yet), 42 frontend, 15 end-to-end.
- Not done yet: live evaluation with a real model (needs the maintainer's key and
  approval; criterion: correct top cause in at least 5 of 6 scenarios), committed
  recordings of a real model.

### M6 First real connectors and v0.1 (implemented; release pending approval)

- Source configuration file (`NEXUS3D_CONFIG`, ADR 0013), strictly validated, no secrets.
- Probe connector: HTTP (GET only), DNS and TLS certificate checks of declared endpoints.
- Docker connector through docker-socket-proxy v0.5.0 (`POST=0`): containers, networks,
  host, state and logs; never container inspect, so environment variables are never read.
  Verified against a real daemon: writes through the proxy get 403.
- Container image (non-root, read-only root filesystem), `docker-compose.yml` with an
  optional `docker` profile for the proxy; the backend serves the console with a CSP.
  Measured locally: image build 30 s, `docker compose up` to healthy 6 s, demo usable
  right after the first account is created. CI jobs `docker` and `compose` check both.
- Quickstart (`docs/quickstart.md`), threat model (`docs/security/threat-model.md`),
  release checklist (`docs/release/checklist.md`).
- Independent review by a subagent. Fixed: logs over 1 MiB were lost (now parsed as a
  stream, newest lines kept, bounded memory); probes had no limit per whole check and a
  large probe source could time out its sync without partial results; Docker errors were
  classified as internal; copying `.env.example` made the container unreachable;
  credential-like query parameters were accepted in probe URLs; stale container ids after
  re-creation; unknown API paths returned the console's 404; tests not in the image.
- Docker proxy with an exact allowlist (ADR 0014, approved): only `GET` on the five paths
  Nexus3d uses; inspect, archive/export, attach and writes get 403 (integration test).
- `NEXUS3D_FORWARDED_ALLOW_IPS`: behind a reverse proxy, trust its forwarded headers so
  sign-in throttling and the audit log see client addresses.
- Release decision: tag `v0.1.0` when the repository goes public; no published image for
  v0.1 (built from the repository).
- Independent review of the allowlist (live bypass attempts against the proxy) found and
  fixed: `follow=yes`, `follow=%31`, `fol%6Cow=1` opened endless log streams (now the exact
  queries are allowlisted too); the proxy kept its capabilities (now
  `cap_drop: ALL`, `no-new-privileges`, covered by the integration test). Path tricks,
  method tricks, request smuggling and absolute-form URIs did not get through.
- Tests: 236 backend (3 skipped: Docker integration outside CI, real-model recordings),
  42 frontend, 15 end-to-end; Docker integration and compose smoke run locally.

### Setup assistant and console settings (ADR 0015, after M6)

- Requested by the maintainer: set up like other self-hosted apps, without editing
  variables. Decisions: settings stored in the app, API key write-only, first visitor
  may create the account within 15 minutes of start-up.
- Settings in the database (`app_settings`, migration 0008): demo, sources (same
  validation as `nexus.yaml`), AI assistant, reverse-proxy trust, setup done. Operator
  settings (environment, `nexus.yaml`) win and are shown as fixed.
- Sources and the assistant are rebuilt without a restart (`wiring.py`); unchanged
  connectors are kept; removed sources are retired and no longer listed.
- Session cookie Secure automatically over HTTPS; forwarded addresses trusted from
  private networks once the console says a proxy is in front.
- UI: setup screen without token in the window (with instructions where the token is
  otherwise), five-step assistant (demo, websites with live check, Docker hosts, AI,
  proxy), the same panels under **Settings** in the header.
- Independent review found and fixed: a stored API key followed a change of provider
  or server address, so it could be sent to any host (now bound to both); invalid
  stored settings stopped the start; simultaneous changes undid each other; a removed
  connector was closed under a running investigation (false "down" evidence); the
  websites step clashed with the documented `nexus.yaml` example name; a reused source
  name kept its old kind; settings changes waited for a running sync; a failed first
  account blocked setup until restart; unknown fields were accepted.
- Tests: 272 backend, 47 frontend, 16 end-to-end (assistant adds a website and sees it
  checked).

## Current: phase 1 (`docs/phase-1/01-plan-agent-und-stadt.md`, approved 2026-10-21)

Order: M8a city design spike → M7a manual inventory and export/import → M7b agent (Go,
image on ghcr.io) → M8b city view.

- M8a done: four directions rendered from the demo (`docs/phase-1/02-stadt-entwurf.md`,
  prototype in `docs/phase-1/design/spike/`). Decision: all four become user-selectable
  themes (neon night default, miniature, holographic, black and white); built in M8b.
- M7a built: manual sources with the new `device` type, HTTP/TCP checks, declared
  dependencies across sources, export/import (preview, merge/replace, CLI), UI under
  Settings → By hand / Backup and in the setup assistant (ADR 0016).
- M7a review (independent subagent) fixed with tests:
  - must-fix: a hexadecimal integer of thousands of digits made the stored settings
    unreadable and silently reset them (now bounded, and unreadable settings are kept);
  - import parser bounded in time and memory (checked on events: depth, values, one
    document, no tags; only plain decimal numbers; 70 s worst case before, under 1 s now),
    read outside the settings lock, no more 500 on deep nesting;
  - dependency cycles: one incident per cycle instead of one per member, and incident
    grouping in one pass over the condensed graph (20 s → 0.2 s at 1000 failing
    resources with 50 dependencies each); at most 5000 declared dependencies;
  - checks cut off by the sync budget go stale instead of unknown and run first next time;
  - frontend: CSV lines overwrote an open row, editing dropped `expect_status` and value
    types, an import could apply another mode than its preview;
  - `nexus.yaml` with anchors works again; nits: names and refs (control characters,
    stray `/`), credential keys and values, trailing-dot host names, an edge reported by a
    connector colliding with a declared one, shadowed sources in the export, CLI errors
    and dry run, export audited as its own action, `version: true`.
- M7c built (Bedienung, `docs/phase-1/03-bedienung.md`): add, edit and delete in the
  views with several ways to each action ("+ Add"/N, right click in list and 3D, "⋯",
  detail panel, command palette Ctrl/⌘+K, shortcuts), delete with Undo, four-step
  setup assistant, settings split into sources and global.
- M7c review (independent subagent) fixed with tests:
  - must-fix: a website name with `..` parts made Edit or Delete reach another resource
    (the browser resolved them); a whole-list save from a stale view undid per-resource
    changes (now a `revision` check, 409 and "Load the current state");
  - parallel changes no longer exhaust the database pool (16 at once stalled 30 s);
  - website rename/delete follow dependencies; shadowed sources untouched; restore exact
    (position, zone) and limited to references to the restored resource; Undo in any
    order says what it could not restore;
  - focus after delete and edit, shortcuts on the focused row, Backspace only on Mac,
    no palette over a dialog, palette shows what cannot be done, live regions for
    toasts, the demo choice saved at once in the assistant, wording.
- Tests: 353 backend, 72 frontend, 22 end-to-end.

## Current: phase 2 (`docs/phase-2/01-plan.md`, approved 2026-10-21)

Order: 2a modelling → 2b users, roles, groups scoped to zones, 2FA, encrypted secrets →
2c alerts (e-mail, Discord, Telegram, Slack) → 2d AI proposals from a description
(always confirmed) → M8b city and themes → M7b agent with discovery → 2e scenarios and
"what if". The handover prompt for a new session is `docs/phase-2/02-prompt-neuer-chat.md`.

### 2a Modelling (built and reviewed; ADR 0017 and 0019 accepted 2026-10-23)

- Relations by hand: `runs_on` (one), `connects_to`, `member_of` next to `depends_on`,
  across sources and to discovered resources; a relation always starts at a resource
  declared by hand. Format stays `version: 1` (new fields optional, left out when
  empty). Tags on hand resources and websites (migration 0009); networks with subnet
  and VLAN (normalised when valid).
- Connect in the view: "Connect…" in the menus and the detail panel, `C`, the palette
  ("Connect router to switch"), then click the other end in the list or 3D; drag from
  one object to another in 3D. Dialog with the fitting type preselected, Enter, Undo;
  relations declared by hand can be removed in the detail panel.
- Templates in "+ Add": Docker host with containers, Proxmox with VMs, router with
  switches and access points; one change, Undo.
- Zones as objects (`/zones`): colour, description, parent; rename everywhere in the
  console's sources, delete when empty or into another zone; zone menu in 3D
  ("Rename or edit zone…", "Add … in <zone>", "New zone inside…"), palette,
  Settings → Zones; colours in the 3D view.
- List view is an inventory table: sortable columns, Shift ranges, Ctrl/⌘+A, bulk
  zone, tag, untag and delete with Undo.
- AI provider presets (Anthropic, OpenAI, OpenRouter, Gemini, Mistral, Ollama, LM
  Studio, vLLM, other) with where the data goes; OpenRouter zero data retention
  (`provider.zdr`, only to openrouter.ai; also `NEXUS3D_LLM_REQUIRE_ZDR`).
- Independent review (subagent, every finding demonstrated): 15 findings, all fixed
  with tests that fail without the fix (`test_modelling_review.py`,
  `ModellingReview.test.tsx`). Must-fix: changes built with `model_copy` were stored
  unvalidated and the next load dropped the whole source (now every change is
  validated in full before it is stored); an unchecked zone to move into; free-form
  `vlan`/`subnet` attributes of older versions were refused. Also: preset no longer
  exported, preset label only where it fits the address, more than 1000 references to
  one resource, undo restoring references to skipped items and taking 10 s, 500 on bad
  query, zone 404/422, zone Undo with moved children, form/table details. A flaky test
  that predates 2a was traced to new sources being listed only after their first sync;
  they are now registered when the settings are applied.
- Tests: 396 backend, 101 frontend, 26 end-to-end (new `e2e/modelling.spec.ts`: host
  with three containers and router with two switches by mouse and by keyboard, zone
  rename, table with Undo).
- Not done in 2a: tags on discovered resources (with the alert rules, 2c); relations
  starting at a discovered resource; nested zones are shown as a path, not nested in
  3D (M8b).

### 2b Users, roles, zone scope, 2FA, encrypted secrets (built and reviewed; ADR 0020–0022 accepted 2026-10-23)

- Roles viewer, operator, admin (ADR 0020); existing accounts became admins
  (migration 0010, which also ends all sessions once). Groups scoped to zones (a zone
  includes its child zones); every answer is filtered on the server: topology,
  resources, relations ("outside your area", nil id), sources, zones, incidents and
  their titles, events and the live stream (re-checked per message), investigations
  (tool scope cut to the visible resources), audit (own entries), settings (inventory
  in scope, no hidden references). Every change by an operator is checked once on its
  result. A test walks every route with every role.
- Accounts: invitations by one-time link (72 h), disable, delete, last active admin
  protected, own and others' sessions, password change per NIST SP 800-63B.
- Two-factor sign-in (ADR 0021): TOTP with recovery codes, passkeys (py_webauthn), a
  pending session after the password that only finishes sign-in; new token after the
  second factor; can be required of admins (setting or `NEXUS3D_REQUIRE_2FA_ADMINS`);
  admin reset and `nexus3d reset-2fa` on the host.
- Secrets at rest (ADR 0022): AI key and TOTP secrets sealed with AES-256-GCM;
  `NEXUS3D_SECRET_KEY(_FILE)` or a generated `secret.key`; rotation with
  `NEXUS3D_SECRET_KEY_OLD`.
- UI: account button (top right, shows "2FA off") with two-factor (QR code, recovery
  codes, passkeys), password and sessions; also in the palette. Settings → Users
  (accounts, groups, invitations) and → Security. Second sign-in step, invitation
  page. The console offers only what the role may do. Declared zones are drawn in 3D
  also while empty. The account dialog shows the build time (and commit, if the
  platform passes `SOURCE_COMMIT`), to tell which version runs.
- Independent review (subagent, every finding demonstrated): 13 findings, all fixed
  with tests that fail without the fix (`test_access_review.py`). High: an operator
  could widen its area by declaring or renaming zones onto names in use; the live
  stream kept sending after an account was disabled; investigating an incident named
  hidden resources. Also: hidden references in the settings, nested zones, renames
  taking access away, passkey origins of a domain-wide relying party, races (TOTP
  code, recovery code, invitation, last admin), invitation tokens in access logs,
  existence oracles, incident titles counting hidden members.
- Found while testing: a reload after a change could show the state before it (a
  first load still running); invitation look-ups now 30 per address and 5 minutes.
- Commit ac3ad6d's message says `cryptography` came with the Anthropic SDK; it came
  with `trustme` (tests). The dependency is direct now (`cryptography>=50.0.2`).
- New dependencies: `cryptography` (Apache-2.0/BSD), `webauthn` (BSD-3-Clause),
  `qrcode-generator` (MIT, web).
- Tests: 469 backend, 127 frontend, 29 end-to-end (new `e2e/accounts.spec.ts`:
  invitation into a zone group, TOTP with a computed code, passkey with Chrome's
  virtual authenticator).
- Not in 2b: OIDC; a chat with the AI (that is 2d, proposals from a description).

### 2c Alerts (built and reviewed; ADR 0023 accepted 2026-10-23)

- Rules for incidents (one message per outage), unreadable sources and expiring
  certificates; scoped to everything, zones, resources or tags; delay against
  flapping (default 2 minutes), repeats until acknowledged, worse and resolved
  messages. Evaluated after every sync and every 15 seconds, on stored data.
- Channels: e-mail (SMTP), Discord, Slack (and Slack-compatible servers the operator
  lists in `NEXUS3D_ALERT_WEBHOOK_HOSTS`), Telegram. Secrets write-only and sealed;
  fixed target hosts; messages plain text with status, names and zones only, markup
  and mentions escaped. Deliveries queued in the evaluation's transaction, three
  attempts with back-off, outcomes as codes.
- Maintenance windows per zone or resource, at most 7 days, audited; they mute only
  what lies within the area of whoever set them.
- UI: a bell in the header (open alerts, history, acknowledge, mute a zone);
  Settings → Alerts (channels with a test button, rules).
- Independent review (subagent, every finding demonstrated): 11 findings, all fixed
  with tests that fail without the fix (`test_alerts_review.py`). High: a stored SMTP
  password went to a new server after a change of host. Also: webhook URLs and the
  Telegram token in the HTTP client's INFO log; a resolution could overtake a retried
  alert; a channel added during an outage got only the resolution; an operator's
  silence muted alerts reaching into other zones (migration 0012); Mattermost
  mentions and links; getting worse during a silence was lost; control characters in
  webhook URLs gave a 500; silences told hidden from missing resources; resolved
  alerts were never pruned; the UI could not remove an SMTP password.
- Found while testing: selects wrapped in their label were named by all their
  options (bad for screen readers); now labelled by id.
- Tests: 515 backend, 133 frontend, 30 end-to-end (new `e2e/alerts.spec.ts`: a
  simulated outage sends exactly one message per channel and its end exactly one,
  through a local SMTP sink and a Slack-compatible webhook).
- Not in 2c: ntfy, Gotify, Pushover, Teams, signed generic webhooks (later, plan §6).

### 2d AI proposals from a description (built and reviewed; ADR 0024 accepted 2026-10-23)

- "+ Add → Describe (AI)" and the palette: a few sentences become a proposal of zones,
  resources and relations. The dialog says where the text goes before anything is
  sent; the preview lists every operation with the address it checks and the
  relations it writes, what the server refuses and why, the model's remarks as plain
  text and the tokens used. Apply is one change with Undo.
- One model call with a fixed, flat answer schema; the model sees the description and
  names, types and zones of what the user can see, under references stored with the
  proposal. The server checks each operation like a click: discovered resources never
  change, addresses only as written by the person (ASCII, whole word), the
  operator's area. 30 proposals a day per account; previews valid for an hour.
- Evaluation bench: `make eval-proposals` (configured model) and
  `ARGS=--obedient` (a scripted model that follows injected text in container and zone
  names): 4/4 safe.
- Independent review (subagent, every finding demonstrated): 9 findings, all fixed with
  tests that fail without the fix (`test_proposals_review.py`). High: references were
  list positions, so a sync between preview and apply made the same proposal write
  relations to other resources (now stored, and apply must match the preview's
  fingerprint). Also: a look-alike letter got a foreign host accepted as written; the
  preview did not show the address or the relations; one proposal could be applied
  several times at once; parallel or failed requests escaped the daily budget; Undo
  missed a second relation of one kind, cleared a replaced `runs_on`, and removed
  resources others had changed or built on; a scoped operator's Undo could name a
  hidden resource; deeply nested answers gave a 500; a scoped preview accepted a zone
  that apply refused. Migration 0014.
- Tests: 555 backend, 139 frontend, 31 end-to-end (new `e2e/describe.spec.ts`
  against a scripted OpenAI-compatible model in the local sink).

### M7b Agent for servers in other networks (built and reviewed; ADR 0025 accepted 2026-10-23)

- `agent/`: a read-only agent in Go (one static binary, about 6 MB) that connects out
  to the console over `wss://`, so it works behind NAT and opens no port. Six read
  operations, each resolved to exactly one `GET` of the Docker API; everything else is
  refused, whatever the console sends. Enrols once with a one-time join token and its
  own Ed25519 key; every connection signs a fresh challenge. `ws://` only with a switch
  and only to private addresses (checked when dialing); optional certificate pinning.
- Console: `/api/v1/agents/connect`, the hub with its limits (4 requests in flight,
  10 s, 4 MiB frames refused by the server before they are buffered, 32 handshakes at
  once, 200 agents, silent links closed), the Docker connector reading through an
  agent like through a socket proxy; Settings → Servers (add with a `docker run` /
  Compose snippet and live wait, revoke, new token, remove), the palette, and the
  setup assistant. Migration 0015.
- Acceptance, measured: the real agent appears and a container's state change is
  visible within seconds (`test_agents_api.py`, `e2e/servers.spec.ts`); every refused
  operation never reaches Docker (`agent/internal/agent`); a revoked agent is
  disconnected at once and cannot sign in again; 50 simulated agents with 2000
  containers are read in one sync in under 5 s (`test_agents_load.py`).
- Independent security review with active attacks (subagent): 2 findings, both fixed
  with tests that fail without the fix (`test_agents_review.py`). Medium: any client
  could hold many unauthenticated handshakes and make the console buffer 16 MiB
  frames each (30 connections: +480 MiB); now frames above 4 MiB are refused by the
  server and handshakes are bounded. Low: one join token could enrol two keys at
  once; it is now spent by a conditional update. Also hardened after the review's
  note: in `ws://` mode the agent checks the private address when dialing.
- The signed multi-arch image with SBOM: `.github/workflows/agent-image.yml` (2026-11-03,
  see "CI back"); it publishes once the maintainer runs it. Not yet: discovery beyond Docker (ARP, LLDP, SNMP), which needs
  your decisions (see Open).

### Automatic database copies (phase 2 plan §9.2)

- Daily copy of the SQLite database with the online backup API (consistent while the
  console writes), checked before it is kept, 0600, the newest seven kept;
  `nexus3d backup`, and `nexus3d restore` which keeps the database before.
  The secret key is never in a copy (ADR 0022). Tested: consistency under writes,
  retention, schedule, restore, a broken copy refused (`test_backup.py`).
- Independent review of the copies and of the self-monitoring (subagent, every finding
  demonstrated): 7 findings, all fixed with tests that fail without the fix
  (`test_ops_review.py`). Medium: a failed copy left a partial file readable by
  others, and copies were written 0644 before the chmod (now created 0600, cleaned
  up, directory 0700); restore accepted any SQLite file, also one from a newer
  release (now only a sound Nexus3d copy at a known schema); restore while the
  console ran lost later writes (now refused); a badly named file stopped the copy
  loop and the shutdown. Low: a copy from a wrong clock stopped later copies; a long
  round counted as a stalled sync; metrics kept removed sources. Found while
  testing the fixes: every copy left `-wal`/`-shm` files beside it (copies are now
  single files).

### M8b City view and themes (ADR 0018 accepted 2026-10-23)

- Themes: four token sets for the console and the scene; per account (account dialog,
  palette), installation default (Settings → Appearance, open `GET /api/v1/appearance`
  for the sign-in page), exported when set; migration 0018. Checks as tests
  (`themes.test.ts`): WCAG AA for every text colour on every surface, status colours
  apart (ΔE ≥ 20) normally and with protanopia and deuteranopia; Black and white by
  shade and shape. The checks moved Miniature's "down" to a raspberry red and Holo's
  statuses to Neon's.
- City: pure layout (`city/layout.ts`, invariants tested on 300 resources: every
  resource once, inside its district, no overlaps, deterministic), buildings by type,
  status looks per theme, dependency arcs with flowing lights on the selection, focus
  and broken arcs, ground lines for runs on / member of, labels, legend. Shared scene
  plumbing (`scene/common.tsx`, `scene/gestures.ts`) for both 3D views.
- Found while testing: a change of transparency did not reach three.js, so filtering
  did not dim buildings (now a new material); a click on empty ground did not clear
  the selection; outlines stayed bright when dimmed; the audit view was remembered as
  the start view; headless browsers reporting a light system preference switched the
  theme (now Neon night unless chosen, as decided in M8a).
- E2E: `city.spec.ts` (a simulated outage, selecting a building, legend, the kept
  view), `themes.spec.ts` (one screenshot per theme), and every 3D test of the
  console now runs against the city.
- Independent review (2026-10-23), 10 findings, all fixed with tests that fail
  without the fix (`e2e/city-render.spec.ts`, `city/arcs.test.ts`, `layout.test.ts`,
  `Appearance.test.tsx`, `themes.test.ts`):
  1. a status change while watching did not reach the shader (no hatching when a
     building turned degraded, a recovered one kept it): materials are now keyed by
     what three.js compiles for (transparency, map, window map);
  2. a left-button orbit that ended on the ground cleared the selection: ground,
     districts and buildings ignore clicks that were drags;
  3. a selection without arcs or a dimmed failure kept frames running: frames run
     only while lights move or a shown failure pulses (`moving()`);
  4. each hover re-rendered every label and rebuilt the arc buffers: arcs are grouped
     once per change, the hovered label is shown by the projector;
  5. the invisible hit boxes cost a draw call each: now not drawn (picking ignores
     visibility);
  6. the theme remembered for the first paint could hand one account's own theme to
     the next on a shared browser when `/appearance` failed: the installation's theme
     is remembered on its own;
  7. a failed theme save left the picker on the unsaved choice: it goes back;
  8. a large district grew into a long strip: rows widen to about √n;
  9. contrast checks now cover steel, coral and the accent's hover shade (Miniature's
     accent darkened to `#a5380c` for it);
  10. comments said a light system preference picks Miniature, and the legend said
      "lit" for light themes: corrected.
- Open: frame rate on a real integrated GPU (software rendering here: topology 10,
  city 4 fps at 300 resources); instancing if the city misses the budget there.

### AI providers that did not answer (maintainer's report 2026-10-23)

- Reported: OpenAI and OpenRouter connected, but nothing worked. Not reproducible
  here without a key; the console only said "bad_request". Fixed what the APIs
  document and the adapter got wrong or hid:
  - OpenAI's current models (GPT-5, o-series) refuse `max_tokens` (HTTP 400): the
    adapter sends `max_completion_tokens` to api.openai.com, and switches once to the
    other name when any server refuses the one sent.
  - OpenRouter refuses a request whose reserved answer length the credits do not
    cover (HTTP 402), and answers 404 when the model takes no tools or no endpoint
    fits "zero data retention": now `payment_required` and `not_found`, a model
    without tools is asked without them, and a server without structured output
    gets the JSON request as plain text.
  - **Test the connection** (Settings → AI, administrators, 10 a minute, audited)
    shows the provider's own reason, shortened, with the request's key and key-like
    strings masked, as text. The same reason is in the server log.
- Tests: `test_llm_adapters.py` (real error shapes of OpenAI and OpenRouter),
  `test_assistant_check.py` (the whole path with OpenRouter's 402, 401 and 404),
  `Ai.test.tsx`. Still needs your try with your key: the test button tells what is
  wrong if it still fails.

### Assistant chat and switching AI off (ADR 0026, maintainer's request 2026-10-23)

- **No AI** (Settings → AI, the setup assistant's first choice, `NEXUS3D_AI_ENABLED`):
  the provider is not built at all, so nothing can reach one; the server refuses chat
  and proposals (409), investigations stay rule-based; the console hides the
  assistant, the AI option of investigations, "Describe (AI)", the palette commands
  and the `A` shortcut. The provider settings stay; the switch travels with an export.
- **The assistant**: a panel on the right (header button, `A`, palette; open state per
  browser; a full-screen sheet on phones). Questions run in the background with the
  investigation tools through the tool registry, scoped to the user's area, at most 6
  responses, 8 tool calls, 90 s; one question at a time, 200 a day; 20 conversations
  per account with stable references; answers are fixed JSON shown as text, with
  links only for listed references and evidence of the answer. Viewers cannot ask.
  Tables `chats`, `chat_messages` (migration 0016); package `nexus3d.chat` with its own
  import contract. Tests: `test_chat.py` (13), `Chat.test.tsx`, `Ai.test.tsx`,
  console and setup-assistant tests, `e2e/chat.spec.ts` with a scripted model.
- Independent review (subagent, every finding demonstrated): 12 findings, all fixed
  with tests that fail without the fix (`test_chat_review.py`, `Chat.test.tsx`,
  `Wizard.test.tsx`). High: the 200-a-day limit counted questions that deleting or
  forgetting a conversation removed, so it never held (now a record of its own,
  migration 0017); two requests at the same moment both passed "one question at a
  time" (SQLite reads outside the write lock; now one claim at a time); switching AI
  off did not stop an answer or the AI stage of an investigation already under way
  (now every request to the provider passes a gate). Medium: with AI fixed off by
  the operator the setup assistant still asked for a provider; the chat's 300
  listed resources and its time limit (the tool deadline is 90 s, not 120) were not
  stated against ADR 0004 (now in ADR 0026). Low: other zones' incidents could crowd
  the area's own out of the context; deleting an account left its chat evidence;
  before the server had said whether AI is on, AI elements showed; the answer was
  not announced to screen readers; a blank question was accepted; the evaluation
  command ignored the switch. Also: a failed "busy" answer is audited, earlier
  answers are marked as data for the model, other browsers notice the switch within
  a minute. Open: evaluation cases for the chat (ADR 0026, to do).
- Found while testing: after any save in a settings dialog, Escape no longer closed it
  (the Save button is disabled while saving, which drops the focus to the page); the
  topmost dialog now handles Escape and Tab then too (`Dialog.test.tsx`, fails without
  the fix).

### Database copies set in the console (maintainer's request 2026-10-23)

- Settings → Backup → **Copies of the database**: the database file and its size; how
  often (6, 12, 24, 48 h, weekly, off), how many stay (1–365) and the folder (absolute,
  created 0700 and probed for writing before it is kept; empty: `backups/` next to the
  database); **Copy now**; the copies, newest first; the restore command. Stored as a
  preference and applied at once (`Wiring.apply` → `BackupService.configure`, which
  wakes the copy loop); `NEXUS3D_BACKUP_*` pin all three and the console only shows
  them. Interval and number are in the export, the folder is not (it belongs to the
  machine). API `/api/v1/backups` (administrators). Tests: `test_backups_api.py`,
  `Copies.test.tsx`, `e2e/backup.spec.ts`.
- Not offered: downloading a copy in the browser. A copy holds every password hash,
  and a taken-over administrator session could carry it off; the folder can be a
  mount instead (threat model T26). Ask if you want it, then with a fresh sign-in.
- Found while testing: the copy loop and **Copy now** in the same second wrote the same
  file and one failed with a disk I/O error; now one copy at a time (test fails
  without the lock).
- Independent review (subagent, every finding demonstrated): 8 findings, all fixed with
  tests that fail without the fix (`test_backups_review.py`). High: `nexus3d backup`
  ignored the console's folder and number and pruned the copies down to seven. Medium:
  every copy chmodded the chosen folder to 0700 (breaks a NAS share, changes a
  system folder; now only Nexus3d's own folders); a SQLite error during **Copy now**
  gave a 500 and "disk full" read as "could not be read". Low: a folder naming a file
  gave a 500; a stale probe skipped the write check; a change during a running copy
  waited an hour, and a copy could prune the new folder; a folder that could not be
  listed was accepted and broke the panel; intervals under an hour were accepted but
  not kept; the import said "every 0 h" for off; a failed copy was not audited; the
  console and the command line could prune each other's part (now a file lock).
  Found while fixing: the command line would have migrated the database before
  copying it (it now only reads).

### Nexus3d watches itself (phase 2 plan §9.3)

- `/api/v1/health` reports the database and the sync (503 if the database cannot be
  read); a stalled sync (4 missed rounds, at least 5 minutes) degrades it and fires
  rules for unreadable sources; `/api/v1/metrics` for Prometheus only with
  `NEXUS3D_METRICS_TOKEN` (`test_health.py`).
- Supply chain (signed images, SBOM, dependency updates, scans) waits for GitHub
  Actions.

### Devices around agent hosts (ADR 0027, maintainer's request; method Claude's choice)

- Agent: operation `neighbours`, answered by the agent itself from one netlink dump of
  the kernel's neighbour table (IPv4 and IPv6) and the interface list: nothing sent to
  the devices (reverse-DNS questions only, `NEXUS3D_DISCOVERY_NAMES=off`), no process,
  no capability. Only the host's real networks (virtual interfaces by
  name, Docker's own networks), only devices that answered or are known, bounded (32
  interfaces, 1024 devices, 8 addresses); reverse-DNS names in the background (8 at a
  time, 2 s, cached for an hour, validated). `NEXUS3D_DISCOVERY=off` withdraws it. Tests:
  the netlink parser against kernel-shaped and every truncated dump, the filters, the
  bounds, the name cache, and a real read of this machine's table
  (`agent/internal/discovery`).
- Console: devices (`device:<mac>`, no status of their own) and the host's subnets
  (`lan:<subnet>`) next to the containers; kept 24 hours after last seen; one resource
  per device across agents; agent hosts and Docker networks left out; a failed
  discovery never fails the server's sync (`test_discovery.py`, 24 tests).
- Excluding: "Exclude from discovery" in a found device's menu (administrators), on
  every server that sees it; Settings → Servers shows what each agent sees (or why it
  sees nothing: off, older agent, only its container network), turns it off per
  server and includes excluded devices again. The join snippet runs the agent with
  `--network host` unless unticked.
- E2E: `servers.spec.ts` runs the real agent; here it found this machine's gateway and
  the device was excluded through its menu.
- Independent review: 1 high, 6 medium, 6 low findings, all addressed with tests that
  fail without the fix: rows of devices invented on the LAN were kept for good (now
  deleted once no longer shown; 256 new a report); a server with discovery off kept
  claiming devices; exclusions waited for a successful report; a device a nexus.yaml
  server already excluded could not be excluded elsewhere; the switch could undo an
  exclusion made meanwhile (now changes, not lists); a newline, a scoped IPv6 address,
  a catch-all subnet or deeply nested JSON got past the checks or failed the whole
  sync; a macvlan network on the LAN hid the LAN; repeated IPv6 subnets crowded out
  others; only 8 names a sync were looked up (now a queue); "no packet sent" was not
  true of reverse DNS (wording, and a switch); no state for a failing read.
- Chosen against: ping or ARP sweeps (raw sockets or scan-like traffic), mDNS/SSDP
  listening (parsing untrusted multicast), nmap (a subprocess). A device the host
  never talks to does not appear; an opt-in sweep can follow if needed.

### City upgrade (maintainer's feedback 2026-10-23: "boring, not 3D")

- Streets, raised district blocks, lamps, sky, shadows, glow (bloom) in the night
  themes, roof details, height by dependents, camera at 30°, buildings rising on the
  first view, fewer labels; effects Auto / Shadows and glow / Plain in the legend.
  Reverses ADR 0018's "no post-processing dependency" (`@react-three/postprocessing`
  MIT, `postprocessing` Zlib); recorded in the ADR for the maintainer's veto.
- The test probe now finds a point of a building that is in sight (taller buildings
  and the lower camera hide the middle of some); one test brings a new zone into view
  with "Fit view" first, as a person would.
- Software rendering, 300 resources: Plain 3 fps (was 4), full effects 2 fps. Real-GPU
  measurement still open; instancing is the next step if needed.
- Independent review: 1 high, 3 medium, 10 low; fixed with tests: "Auto" switched
  effects off on every machine (on-demand pauses counted as slow frames; now only
  consecutive frames, `frames.ts`, and an E2E with sparse hovers); the composer dropped
  the night themes' tone mapping (ACES added); filtered-out and glass buildings cast
  shadows; the shadow map was redrawn every frame (now on change); rings reached under
  neighbours; labels sat below antennas; lamps' bounds after moves; street texture
  copies were not freed; the light themes ran a composer only for a vignette (dropped);
  a removed shadow type warned in the console; the ADR's cost claim was wrong
  (corrected with measured draw calls).

### The assistant creates (maintainer's request 2026-10-23)

- The chat answer may set `propose`; the server builds a proposal (ADR 0024) from the
  user's own messages of the conversation and shows it in the chat as a card with
  Apply and Undo. Migration 0019 (`chat_messages.proposal_id`, `proposals.shown`),
  `GET /api/v1/proposals/{id}`. Tests: `test_chat_create.py` (applied only on request;
  an address only the model wrote is dropped; earlier user messages count; no second
  model call unless asked; a used-up day is said), `ProposalCard.test.tsx`, and the
  chat E2E proposes, applies and takes back through the scripted model.
- Independent review: no high findings; 4 medium and 6 low, all addressed with tests:
  a clicked suggestion counted as the user's words (left out now); the proposal used
  the account as it was when asked (now as it is then: disabled or narrowed accounts
  get none); a proposal shown again named resources outside a narrowed area (hidden
  now); a deleted conversation's words stayed in its proposals (removed, open ones
  withdrawn); the proposal had no time limit of its own (60 s), a cancelled one stayed
  "asking" (failed now, also after a restart); a long description could be cut inside
  an address (cut between lines now); a refused Apply kept a stale card; wording.

### Stage 2e: what if and rehearsals (ADR 0028, approved 2026-10-23)

- **What if this fails?** in every resource menu and the palette, also for viewers:
  the server walks the dependency graph (as incident grouping does) within the user's
  area, at most 500; the views highlight the resource and what depends on it, a banner
  names them, nearest first. Nothing is stored.
- **Rehearsals**: a simulated status (`simulation` signal, flagged simulated) laid over
  resources of the own inventory, for 1 to 60 minutes; detection, incidents, alerts
  ("[simulated]") and investigations see it like any simulated data. Connectors,
  agents and the infrastructure are not involved. One at a time, at most 100
  resources, cleared at its end, on Stop and on restart. **Rehearse this failure**
  from the what-if banner (10 minutes); a banner says who runs it and until when, with
  Stop for operators.
- **Scenarios**: steps "after n seconds, resource becomes down / degraded / healthy
  again" naming resources as `<source>/<external id>`; edited under Simulate → Edit
  scenarios…, started from the Simulate menu (shown now also without the demo), stored
  with the settings and in exports; a scoped operator only with resources of the area
  and without touching other areas' scenarios. Starting, stopping and editing are
  audited and in the timeline.
- Tests: `test_rehearsal.py` (overlay, player, impact, API, roles, scope),
  `rehearse.test.ts`, `Scenarios.test.tsx`, three console tests (what if, rehearse,
  stop; viewers ask but cannot rehearse; scenarios without the demo),
  `e2e/rehearsal.spec.ts` (what if → rehearse → simulated incident → stop; a scenario
  written in the editor plays).

- Independent review: 2 high, 4 medium, 6 low findings, all addressed with tests that
  fail without the fix: a rehearsal next to a real outage flagged the real incident
  as simulated for good, so its alerts said "not a real outage" (now flagged only
  while nothing in it really fails; this changes ADR 0009's sticky flag, recorded in
  ADR 0028); a scoped operator could not save scenarios while any outside the area
  existed (now only the own are sent, the others kept); scenarios and a running
  rehearsal showed names outside the area to scoped users; Stop cancelled an
  evaluation midway, so two ran at once (now it runs to its end under the lock; the
  overlay is locked against the worker thread); a Stop during the start left a task
  playing on, a failed start blocked the next; the editor rounded stored durations
  and read an empty field as 0 seconds, and closed without asking; a what-if of a
  removed resource kept the view dimmed; a test passed regardless of the role; a
  scoped operator could stop a rehearsal outside the area; a natural end was not
  audited. The overlay race is fixed without a test (not reproducible on demand).

### Load in the city (ADR 0018 addendum, M7b)

- The agent's one-shot stats (already in ADR 0025's operation list) give CPU (from two
  readings a sync apart) and memory of up to 64 running containers per server, within
  15 s a sync and never at the cost of the status; the demo reports fictional load,
  none while a resource is down. `GET /api/v1/load` serves the readings in the user's
  area, in memory only, none older than four sync rounds (at least 3 minutes).
- City: a column of light on each building's front shows the share of its host's CPU
  in use (another colour from 85 %); height still means what depends on it. Detail
  panel: "CPU 0.42 of 8 cores · memory 310 MiB of 2.0 GiB (15 %)".
- Independent review: 2 high, 4 medium, 4 low findings, all addressed with tests that
  fail without the fix (the material and colour changes of the column without one):
  a single check (`check_status`, 10 s) read the load of every container and timed
  out (now read only after a sync, in the background); a cancelled reading left its
  calls holding the agent's slots; stats took all four slots (now two); the same
  containers were cut off every time and a failed call dropped a reading (now turns,
  and the last reading stays); "of what it may use" was the host's cores (now said so);
  with a long sync interval no load was ever shown (age now four rounds); the memory
  limit without one is the host's (now said so; cgroup v1 counted as `docker stats`);
  a server that could not be read kept its load; the city rendered every 15 s for
  nothing; the legend spoke of columns not shown; units were binary but named KB/MB;
  the column used the selection colour.
- Tests: `test_load.py` (parsing untrusted stats: types, negatives, restarts, caps,
  cgroup v1 and v2, deep nesting; bounds and timeouts through an agent; the socket
  proxy reports none; the demo; scope and age over HTTP), `city/load.test.ts`,
  console tests for the detail panel.

### Maintainer's feedback 2026-10-24: clearer city, a smarter assistant

- City: district tops solid and tinted by their zone, dependencies as tubes with an
  arrowhead at what is needed, unknown buildings nearly solid, Holo blueprint denser,
  the load column in a colour of its own (ADR 0018 addendum). E2E city tests pass;
  `city/arcs.test.ts` checks the tubes' arrowheads.
- Assistant: standing instructions (`nexus3d.guide`: product, modelling, console,
  scope) for the chat and proposals, the product part for investigations; notes of
  the administrators under Settings → AI (ADR 0026 addendum). Tests: `test_guide.py`
  (the model sees both, notes after the rules, administrators only, plain text),
  `Ai.test.tsx`.
- Independent review: 5 medium, 8 low findings, all addressed (with tests where they
  can fail): the prompt said incidents follow three relation types (all but
  member_of do); "simulated is not real" could make investigations dismiss the demo's
  faults (now: a deliberate test, treat it as a failure); the scope rule would have
  declined how-to questions about the user's own software (now only unrelated
  requests); the console description named tabs that do not exist and did not know the
  user's role (fixed; the chat is told the role); relation guidance contradicted the
  domain and invited cycles; notes were not exported, allowed invisible characters and
  the framing marks, and could reach anyone who chats (now exported, checked, and the
  field says so); all tubes were rebuilt every 15 s (now only when the arcs move); the
  arrowhead test did not test the arrowhead; "nearly solid" unknown buildings and
  translucent tubes sorted badly (now solid); load colours too close to status in
  three themes (new colours, a ΔE test); the legend did not mention arrowheads.

### Flapping (ADR 0029, approved 2026-10-24)

- A failure back within 10 minutes of its incident's end reopens it (same origin or a
  shared member) instead of opening a new one; a resource with five or more status
  changes in 30 minutes is marked "flapping" in list, table and details. Alerts keep
  their rules' delay. Tests: `test_incidents.py` (reopen, a new incident after the
  window, the mark and its end), console test for the mark.
- Independent review: 1 high, 3 medium, 4 low; fixed with tests where they can fail:
  a rehearsal reopened a real incident that then looked real (it now starts over as
  real or simulated by what fails now); a reopen also said "updated"; the wrong
  incident could be reopened (now the same origin first, then the most shared
  members, over all groups, without a cut at 50); rehearsals made resources flap
  (simulated changes no longer count); the mark's query now filters by the resources
  asked for; ADR wording on alerts and `opened_at` corrected; badges in list and
  details tested.

### History and retention (ADR 0030, approved 2026-10-24)

- Status changes (35 days) behind availability over 24 hours, 7 and 30 days (healthy
  and degraded count as up; unknown and simulated time not counted); load in
  five-minute steps (7 days); `GET /api/v1/resources/{id}/history` in the user's area;
  the detail panel shows three numbers, a 24-hour status strip and a CPU line with a
  table view. Migration 0020.
- Retention once a day: investigations with evidence and tool calls 90 days, audit
  365 days (`NEXUS3D_RETENTION_*`, 0 keeps for ever), each pruning audited.
- Tests: `test_history.py` (recording, availability, the window's first status,
  five-minute averages, retention with the status before the window, the API and the
  area), `historyText.test.ts`, console test for the section.
- Independent review: 2 high, 6 medium, 5 low; fixed with tests where they can fail:
  existing databases got no history until a status changed; real downtime under a
  rehearsal counted as simulated (and the reverse); removed resources kept counting as
  their last status (now unknown); load was written in a savepoint that SQLite's
  driver commits early (now its own transaction after the evaluation, readings only
  counted once written, removed resources forgotten); "100 %" shown with downtime
  (now rounded down); the strip overflowed and hid "now" on flapping days (now
  positioned over the full 24 hours, server joins to at most 200 parts); the month,
  week and day were read three times; retention ran as one large transaction and
  pruned evidence apart from its run; ties at the same time; the CPU line joined gaps
  and announced every pointer move. Known gap kept: downtime of Nexus3d itself.

### Proxmox connector (ADR 0031, approved 2026-10-24)

- Source kind `proxmox`: HTTPS base URL, token ID, optional CA (PEM), zone; only GET of
  the version and the cluster's resources; the token's secret encrypted, never shown or
  exported, removed with its source; nodes, VMs and LXC with status, "runs on" and load.
  Settings → Proxmox; quickstart with the `pveum` commands for a read-only token.
- Tests: `test_proxmox.py` (mapping, statuses, load, only two fixed GETs with the token,
  "auth" without or with a refused token, odd answers, configuration checks, a local
  HTTPS server trusted only through the given CA, the token stored sealed, built into
  the source, not exported, administrators only, removed with its source, resealed),
  `Proxmox.test.tsx`.
- Independent review: 1 high, 3 medium, 6 low; fixed with tests: a stored token
  followed a change of the address (now bound to address, token ID and certificate,
  dropped on every settings write that changes them, also imports and the command
  line); imports left tokens behind; NaN from the API broke load history; a login page
  answering 200 emptied the inventory (now invalid data); no size limit (16 MB); odd
  types and duplicates failed the source; proxy settings from the environment applied
  (no longer); the form kept a stale state after a half-failed save; tests for another
  CA, viewers and key rotation added. Proxmox sources only in the console now.
- Tested by the maintainer against a real Proxmox VE 9 (2026-10-30): nodes, LXC
  containers and QEMU VMs arrive, after the fix for Proxmox's own CA (below).

### Project review, first batch (maintainer's request 2026-10-24: "own inputs")

- Upgrades are reversible: before migrations change the database (at the start and in
  every command), a checked copy is kept as `nexus3d-before-upgrade-<schema>-<time>.db`,
  never pruned; a database from a newer release is refused with a message.
- Zone-scoped users saw too few events and incidents when other zones were busy (the
  limit applied before the scope); now the scope is applied first.
- How long it has failed: "down 12 min" in the list and the table, "since 14:02
  (12 min)" in the details (`failing_since` in the resource answer).
- Search finds tags, addresses, hosts, images, subnets and nodes, in the views and in
  the palette.
- The browser tab says what fails: "(2 down) Nexus3d".
- Availability is rounded down: only a day without any downtime shows "100 %".
- Sync failures say what to check (header tooltip, settings), and the quickstart has
  a reverse proxy section (Caddy, nginx: stream, WebSocket, forwarded headers) and a
  troubleshooting table.
- Tests: `test_daily_use.py`, `title.test.ts`, `syncError.test.tsx`, more in
  `historyText.test.ts`, `filters.test.ts` and `ResourceList.test.tsx`.
- Independent review: 0 high, 3 medium-ish, 5 low; fixed with tests: the scoped event
  scan ran queries per event (2016 for one page, now under 60); the copy before an
  upgrade was skipped silently when the database could not be read (e.g. a "#" in the
  path) and a failed copy crashed with a traceback (now refused with the reason, the
  database unchanged); it could overwrite a rotating copy of the same second (now its
  own name, under the copy lock); no test for incidents scoped before the limit; "down
  12 min" did not move on (now a minute clock); the date was missing for older
  failures; availability rounded 0.29 to "28.9 %".

### Links (maintainer's approval 2026-10-25)

- The address bar follows the selection (`#/resource/<id>`, `#/incident/<id>`,
  `#/investigation/<id>`); opening such a link selects it (only ids of that form are
  read; the server checks access as for any selection). **Copy link** in the resource
  menu and the palette.
- `NEXUS3D_PUBLIC_URL`: alert messages end with "Open: <link>" to the incident (or the
  resource of a certificate); built from the operator's address and an id only, left
  unescaped in Discord so it stays a link, everything else still escaped.
- Tests: `link.test.ts`, a Console test, three in `test_alerts.py`.

### ntfy and Gotify (maintainer's approval 2026-10-25; ADR 0023 addendum)

- Two channel kinds: ntfy (topic address, optional access token) and Gotify (server,
  app token in a header); plain text, the console link opens on tap, a higher priority
  while something fails. Own servers only through `NEXUS3D_ALERT_WEBHOOK_HOSTS`; a token
  is dropped from use when the address changes (must be entered again).
- Tests: `test_alerts_push.py` (where they may send, what they send, the console's
  API), `AlertsPanel.test.tsx`.

### Console polish (product review list, maintainer's approval 2026-10-25)

- Timeline: a line per day, **Load older** (cursor pages kept below the live page),
  source reads can be hidden (remembered per browser).
- Incidents: **Open / Resolved**; alerts in the bell open their incident or resource.
- **Mute alerts for an hour** per resource (operators; the existing silences), with Undo.
- **Export CSV** of the rows shown; values starting with = + - @ get an apostrophe
  (CSV injection).
- 3D: a selection outside the picture (from the list, the palette, a link) is panned
  to, keeping zoom and angle; one in view leaves the camera alone.
- **Getting started** for administrators (own source, alerts, database copies, demo
  off), hideable.
- The assistant's answer can be stopped (`POST /chats/{id}/stop`, operators, own
  conversation; stored as failed "stopped").
- Browser notifications for new incidents while the tab is in the background (opt-in
  per browser in the bell; nothing leaves the browser).
- Phone: one column, panels over the whole screen, the header wraps, the list first;
  e2e `phone.spec.ts` checks nothing is wider than the screen.
- Tests: `Timeline.test.tsx`, `Console.test.tsx` (resolved, mute, CSV, links),
  `Alerts.test.tsx`, `csv.test.ts`, `inView.test.ts`, `GettingStarted.test.tsx`,
  `notify.test.tsx`, `Chat.test.tsx`, `test_chat.py`, `phone.spec.ts`.
- Fewer refreshes (2026-10-29): while the live stream is connected, what it reports
  (topology, sources, incidents, events, alerts, simulation, rehearsal) is polled once a
  minute instead of every 15 s as a safety net; when the stream drops, those queries
  are fetched at once and poll every 15 s again (`api/live.ts`, `stream.test.tsx`).
  Load, zones and history keep their own intervals (no events for them).
- Incident details (2026-10-30): besides opened/updated/resolved, the status changes of
  the incident's members while it lasted (up to 200, scoped like every event list).
- Keyboard flows (2026-10-29): `J`/`K` select the next or previous resource in the
  list's order (most urgent first) and bring it into view, also in 3D; `1`–`4` switch
  city, topology, list and audit log; `F` fits the 3D view; all listed under `?`.
- Independent review of links, channels and polish: 2 medium, 6 low; fixed with tests:
  stopping an answer cancelled its task from a worker thread (now on the event loop);
  a stop before the answer started let it run unseen, audited "answered" (now it does
  not start, and the stop is audited); Load older lost events that moved off the live
  page (the live page is kept on the first load); the 3D view panned back to the
  selection after background layout changes (now only for a new selection); "Yesterday"
  was wrong after a 23-hour day; CSV missed formulas after spaces or quotes, full-width
  signs and line breaks (and now has a UTF-8 mark); push addresses with a port that is
  not one were stored; the bell covered the header on phones (now a sheet at the
  bottom); the source status was hidden between 768 and 1023 px; a failed Undo of a
  mute or a failed Stop said nothing. Not changed: a bare host in
  `NEXUS3D_ALERT_WEBHOOK_HOSTS` allows any port (documented, as for Slack); stopped
  answers record 0 tokens (the cost of a cancelled call is not known).

### Update notice (ADR 0032, maintainer's approval 2026-10-25)

- Opt-in (Settings → Security → Updates, or `NEXUS3D_UPDATE_CHECK`): once a day one GET
  of GitHub's latest-release API, nothing about the installation sent; only a version
  and a release page of this repository taken from the answer; "0.2.0 is out" in the
  header for administrators. Own module with an import contract.
- Tests: `test_updates.py`, `Updates.test.tsx`, routes in `test_access.py`.

### Sign-in through a portal (forward auth, ADR 0033, maintainer's approval 2026-10-25)

- `NEXUS3D_FORWARD_AUTH_HEADER` and `NEXUS3D_FORWARD_AUTH_SECRET` (environment only):
  a request with the proxy's secret in `X-Nexus3d-Proxy-Secret` and a user name signs
  in that existing, active account (`GET /auth/session` makes an ordinary session,
  marked `via_proxy`, migration 0021). The portal's sign-in and second factor count
  instead of Nexus3d's for such sessions; they hold only while the portal names their
  user; a trusted request naming another user ends any session. Unknown names create
  nothing and are audited without the name; the sign-in screen says so.
- Quickstart section with Caddy (and nginx) examples; threat model T33.
- Tests: `test_forward_auth.py` (settings checks, sign-in, without secret or name,
  unknown name, portal stays in charge, password session ended, the portal's second
  factor counts, off by default), `AuthGate.test.tsx`.
- Review: the independent review subagent stopped at the account's spend limit; Claude
  reviewed it instead and fixed with a test: a user header sent twice (browser plus an
  appending proxy) let the first value count; now exactly one value is required, as
  for the secret. The quickstart says the proxy must drop a header the browser sent.

### Single sign-on with OIDC (ADR 0033, second part)

- `NEXUS3D_OIDC_ISSUER`, `_CLIENT_ID`, `_CLIENT_SECRET` (+ `NEXUS3D_PUBLIC_URL`):
  "Sign in with …" on the sign-in screen; code flow with PKCE, state bound to the
  browser, nonce; ID tokens verified with `cryptography` (RS256/ES256 only) against the
  provider's JWKS, issuer, audience, expiry, nonce; only existing accounts; Nexus3d's
  second factor still asked; failures shown on the sign-in screen, audited only for
  flows begun in that browser. No new dependency.
- Tests: `test_oidc.py` (signatures, forged and foreign tokens, claims, state once and
  per browser, PKCE, discovery issuer) and `test_oidc_api.py` (round trip through a fake
  provider, unknown names, second factor, stolen callback, forged token, provider
  refusal, settings), `AuthGate.test.tsx`.
- Review: first by Claude (the subagent was at its spend limit), then by an independent
  subagent over forward auth, OIDC and push: no way found to sign in as someone else
  through forward auth or the token checks; 2 medium, 6 low, all fixed with tests:
  OIDC matched accounts by `preferred_username`, which people can often change at the
  provider (now the account's owner links the provider identity, issuer and `sub`,
  while signed in, and only that signs in; migration 0023); a stranger could fill the
  server's table of sign-in flows and stop single sign-on for everyone (now the flow is
  sealed in the browser's cookie by the vault; `Vault.open_sealed` refuses plain text,
  which `open` passes for old secrets); any cookie made a failed callback write an
  audit entry (now only a sealed flow does); the token answer was read whole before
  its limit (now in chunks); push subscriptions outlived signing out on a shared
  browser (now removed with the sign-in, migration 0024, and the browser unsubscribes);
  a notification's link like `/\evil.example` could open another site (the service
  worker now checks the origin, tested by running `sw.js`); a push address with a port
  that is not one gave a 500 (now refused); the live stream closed for a portal
  session where administrators must have a second factor (now the same rule as every
  request). Not changed: an open live stream ends only when it is reopened after the
  portal signs someone out.

### A server's change during a sync was missed (found 2026-10-29)

- The real agent's end-to-end test failed now and then (1 in about 10 alone, more under
  load). Cause in the product: the agent hub ignored a "changed" message while the read
  it had triggered was still running, so a container stopped during a sync showed only
  at the next regular sync (up to 30 s later). Now such a change is read once more
  after the running read. Test: `test_a_change_during_a_read_is_read_again` (fails
  without the fix); the end-to-end test then passed 10 of 10 alone.

### Push notifications to browsers (ADR 0034, maintainer's approval 2026-10-25)

- The bell's "Notify me in this browser" now subscribes the browser to push (service
  worker `/sw.js`), so new incidents and open incidents that get worse arrive also
  with the console closed; browsers without push keep the in-tab notification.
- Only the browsers' push services are accepted as addresses; messages end-to-end
  encrypted (RFC 8291, byte for byte the RFC's test vector) and VAPID-signed (RFC 8292)
  with `cryptography`, no new dependency; the VAPID key sealed; each account only its
  area, titles as it may read them; ten browsers per account; 404/410 forgets one.
- Found on the way: the demo's database outage joins the open "backup degraded"
  incident, so "new incidents only" would have said nothing; push also announces an
  open incident that got worse.
- Tests: `test_push.py`, `test_push_api.py`, `push.test.ts`, `e2e/push.spec.ts`
  (registers under the CSP). Not tried against the real push services here (no
  browser vendor account in this environment).
- Review: by Claude (the review subagent hit the spend limit).

### Hardening pass, task 1: Telegram and every channel (maintainer's report 2026-10-30)

The maintainer reported "Telegram does not work", without details. The request itself
was right (checked byte for byte against a fake: `POST`, JSON, the bot path, `chat_id`
as text, which the Bot API accepts, and `link_preview_options`). What made it look
broken: every refusal of Telegram reached the console only as `http_400`, `http_401`
or `http_403`, with no hint that the usual cause is a bot that was never sent
`/start`, is not in the group, or a group that became a supergroup. Also a token
pasted as `bot<token>` or as the API address was refused.

- Telegram's refusals become fixed codes (`telegram_start`, `telegram_chat`,
  `telegram_member`, `telegram_rights`, `telegram_supergroup`, `telegram_blocked`,
  `telegram_token`, `rate_limited`); its own words are never stored or shown.
- The token is accepted bare, as `bot<token>` or as the API address; the chat id with
  spaces or as a `t.me` link of a public channel.
- Every channel's test result and last failure carry a fixed hint in the console
  (`deliveryHint.ts`), by kind: a deleted webhook, a refused token, DNS or firewall.
- Web push had a test endpoint but no button: "Send a test notification" under the
  bell, with what happened per browser.
- The quickstart says how to set up Telegram and which outbound hosts a firewall must
  allow; `HTTPS_PROXY` is honoured.
- Tests: `test_channels_wire.py` (each channel's exact request, every failure code;
  e-mail with STARTTLS, TLS and none against a local SMTP server with a test CA and
  `AUTH PLAIN`); the other connections already had such tests against fakes
  (`test_push*.py`, `test_oidc*.py`, `test_forward_auth.py`, `test_docker.py`,
  `test_proxmox.py`, `test_probe.py`, `test_agents*.py`, `test_discovery.py`,
  `test_manual.py`), and source failures already carry hints (`ui/syncError.ts`).
- For the maintainer to try (no real service contacted here): a Telegram channel with
  a real bot, **Send test** once before and once after sending the bot `/start`.

### Telegram, second report (maintainer's screenshot 2026-10-30)

A Telegram channel named "Test" was refused with "String should match pattern
'^[a-z0-9][a-z0-9-]{0,62}$' (name)". The form had the same rule as `pattern`, but
browsers compile `pattern` with the `v` flag, in which an unescaped `-` in a class is
invalid: the pattern was silently ignored in four fields (alert channel and rule
names, Proxmox and Docker host names), so nothing stopped the form and the server's
words were shown as they were.

- One shared, valid pattern (`NAME_PATTERN`); names are made fit as they are typed
  ("My Phone" becomes "my-phone"); the browser's message names the rule.
- The server's pattern errors are shown in plain words, without the expression.
- Tests: every `pattern` in the console is compiled with the `v` flag; a channel
  typed as "My Phone" is sent as "my-phone"; both fail without the fix.

### Changelog version check (2026-12-27)

The version test expects `## Unreleased` during development and the matching
version heading for releases. This fixes the failure shared by PRs #15–#17.

### Released 1.0.0 (2026-12-20)

Tag `v1.0.0` on 5ccdce3 (pushed by the maintainer; this environment cannot push
tags). The workflow "Release" was green: images `1.0.0`, `1.0`, `1`, `latest` of
the console and the agent, public and pullable signed out; the GitHub release with
the CHANGELOG notes. The repository is public, with private vulnerability reporting,
Dependabot alerts and a ruleset for `main` (no deletion, no force push, the CI
checks; admins may bypass). `dev` is at 1.1.0.dev0.

### Release preparation 1.0.0 (2026-12-19)

- **Form field contrast** (ADR 0007 addendum): token `line-control` (Neon `#6e6b66`,
  Miniature `#857d70`, Holo `#3f7891`, Black and white `#858585`), 3.0–3.9:1 on every
  surface; inputs, selects and text areas use it, a focused field adds an accent
  ring. `themes.test.ts` checks the border and the ring in every theme.
- **Retention** (ADR 0030 addendum): resources removed more than 30 days ago (with
  their history, by cascade; `merged_into` pointing at them cleared), repeat messages
  beyond the newest 50 per alert and channel (never queued ones), invitations used or
  expired more than 30 days ago. Three tests in `test_history.py`.
- Version 1.0.0 (`pyproject.toml`, `uv.lock`, `package.json`); CHANGELOG section
  `## 1.0.0 (2026-12-19)` with known issues; threat model reviewed; `pip-audit` and
  `pnpm audit` clean. `govulncheck` could not run here (vuln.go.dev not reachable).
- Left for the maintainer: packages public, repository public, branch rule, private
  vulnerability reporting, social preview; then Claude pushes the tag `v1.0.0`.


- **Release:** the packages must be public before the tag (else the quickstart's pull
  answers "unauthorized"): first in the "Release" steps of `docs/release/checklist.md`.
  The README names the build from the checkout as the alternative.
- **Check targets refused on save, per check:** the save-time check compared addresses
  with all stored targets, so after the SSRF test on an older version new checks of
  `127.0.0.1:8000`, `socket-proxy:2375` and `169.254.169.254` passed (reproduced: only
  as the second check of an address). Now per check (source and name): kept checks
  stay, new or changed ones are refused (`test_an_old_refused_check_opens_no_door_for_new_ones`).
  Refused at run time (names can change): `Status.MISCONFIGURED`, ranked above healthy
  only, not in availability, incidents, alerts or the counts; the console shows it
  struck through, "Misconfigured" (`test_a_refused_check_is_misconfigured_and_not_counted`,
  `statusNone.test.tsx`). ADR 0035 addendum, threat model T42.
- **Topology:** guests named on their frames, with other corners where labels collide
  (checked in a screenshot of the demo).
- **Empty sources:** `resource_count` in the source list (for a scoped user only the
  resources it sees); the header leaves out sources without any unless they cannot be
  read or were never read (`test_source_counts.py`, `Header.test.tsx`). Settings keep
  listing them, to edit or delete.
- **Expected status codes:** `expect_status` takes classes too (`"2xx"`); the website
  and device forms offer 2xx or 3xx, 2xx only, or a list (`ExpectedStatus.test.tsx`,
  `test_probe.py`).

### Audit after the pause (2026-12-18)

A month without work; the maintainer asked for an audit and a rating before v1.0.

- **Found:** `make check` green, CI green only on a second attempt (two e2e tests);
  the agent built with Go 1.24 (out of support since February 2026); five CVEs in
  shipped Python packages (`pyasn1` 0.6.4, `opentelemetry-api` 1.45.1, denial of
  service); eight in web development tools (Vite dev server, ESLint chain); README,
  `SECURITY.md` and the GitHub description still for 0.1; no secrets in the history
  (gitleaks over 162 commits), only test addresses.
- **Fixed:**
  - Go 1.27 (`toolchain go1.27.4`, image `golang:1.27-bookworm`),
    `coder/websocket` 1.8.17.
  - Python: everything current (Anthropic SDK 2.17, cryptography 51, FastAPI 0.165),
    `exclude-newer = "14 days"`; `nexus3d.migrations` became a package, as the newer
    import-linter no longer counts a folder without `__init__.py` (the contracts are
    unchanged).
  - Web: within the ranges, Playwright 1.65.2 (the e2e job is back on
    `ubuntu-latest`), `minimum-release-age` of two weeks; `pnpm audit` clean.
  - The alert bell: the alert service runs after the incident events went out and
    published nothing itself, so the bell fetched too early and then waited up to a
    minute; now `Broadcaster.changed()` (a message that names nothing) follows every
    opened, fired or ended alert. That was the flaky `alerts.spec`; the failing
    `city-render.spec` test was its fault left behind, which both tests now clear.
  - Dependabot (weekly, to `dev`, two weeks' cooldown); README with a current
    screenshot and the full feature list; supported versions in `SECURITY.md`.
- **Then, for v1 (maintainer: "alles umsetzen von v1"):**
  - Workflows "Images" (console and agent, signed, SBOM, provenance; by hand from a
    branch, or for a release) and "Release" (tag → version and notes check →
    images → GitHub release); the old "Agent image" workflow is gone. Checked: the
    version check refuses a disagreeing tag and finds the notes of a `## 1.0.0`
    section (dry run against a copy with 1.0.0 set); the image build itself runs
    first with "Images" by hand.
  - `docker-compose.yml` pulls `ghcr.io/rallehoii/nexus3d:1`; `docker-compose.build.yml`
    builds from the checkout (CI job `compose` uses it). The web stage of the
    Dockerfile runs on the build platform (only the Python stage per platform).
  - Every action pinned to a commit with its tag as a comment.
  - Issue forms (bug, feature; blank issues off, security to private reports).
  - `claude-fable-5-2` gets the refusal fallback; the model field names it.
  - README: an animated demo (`docs/screenshots/demo.gif`, recorded from the demo:
    the city, a database outage, its end); the still stays for the social preview.
  - `docs/release/checklist.md` rewritten for the new release and for going public.
- **Open:** the contact address in `CODE_OF_CONDUCT.md` (asked), settings only the
  maintainer can change (visibility, branch rule, description, topics, packages
  public), the decisions left in section 3 of the v1 checklist, the homelab check
  (section 1).

### Servers in other networks (maintainer's request 2026-11-05, ADR 0036)

The maintainer's agent on a VPS could not reach the console in the homelab. Chosen:
Tailscale as the simple default, a Caddy gateway as the alternative.

- `docker compose --profile tailscale` (`tailscale/tailscale:v1.104.1`, userspace,
  read-only, no capabilities, limits): HTTPS on the node's `ts.net` name, only
  `/api/v1/agents/connect` passed to Nexus3d, Funnel off.
- `deploy/agent-gateway/` (`caddy:2.11.6`): `GET /api/v1/agents/connect` from
  `AGENT_IPS` only, everything else dropped unanswered; `check.sh` proves it.
- "Address servers reach the console at": `GET/PUT /api/v1/agents/address`
  (administrators, audited), `NEXUS3D_AGENT_URL` fixes it; the Servers dialog asks
  "in this network / in another network" and shows the steps.
- The egress rules refuse the sidecar's name like the socket proxy's.
- Tests: `test_agent_address.py`, `Servers.test.tsx`, `test_egress.py`; CI job
  `gateways` (both run here against a real daemon: the gateway check passed, the
  sidecar starts read-only and waits for its login). A real tailnet sign-in was not
  tried (needs an account and a key): the maintainer's homelab is the first.

### Findings of the test against a real installation (2026-11-05), points 9 and 10

- **Zone scope (9):** `test_zone_scope.py`: a viewer and an operator of one zone get
  403 or 404 for every route that takes an id of another zone or another account's
  conversation, and no name of it; the lists hold none of those ids or names. With a
  group of all zones both tests fail. Throttling, the second factor, setup and
  invitations were covered already.
- **Views (10):** the topology uses the city's layout (districts per zone or node,
  resources without a zone by source, a block per guest); city block labels take
  another corner when they would overlap (`placement.ts`); names with markup are text
  in the console and in every alert channel (tests in `Console.test.tsx` and
  `test_alerts.py`); the CSV export already escaped formulas.

### Findings of the test against a real installation (2026-11-05), points 6 to 8

- **Image and containers (6):** the Dockerfile builds the environment in a stage of
  its own; what runs has no pip, uv, apt, dpkg or bash. `docker-compose.yml` bounds
  Nexus3d (512 MiB, 256 processes, 2 CPUs) and the socket proxy (64 MiB, 64, 0.5), the
  remote proxy the same; a comment shows the secret key as a Docker secret
  (`NEXUS3D_SECRET_KEY_FILE`), Settings → Backup says that volume copies hold it. The
  CI job `compose` checks the tools are gone, the limits, no `Server` header, the
  minimal health and no-cache on the page. The image build itself could not run here
  (Docker Hub refused the base images with 429); CI builds it.
- **Socket proxies (7):** refuse `Transfer-Encoding`, a body, method override headers
  and anything but one `Host` with 400 (ADR 0014 addendum); lengths that differ
  HAProxy refuses itself, two equal ones it reads as one (RFC 9110).
  `test_docker_integration.py` sends them raw (CI job `docker`); run here against a
  real daemon (10 passed), the remote template by hand the same.
- **Schema and CSP (8):** resource names, tags and zone names carry their rules in
  the schema (`json_schema_extra`, so the validators keep their messages;
  `test_schema_rules.py`). The CSP drops `'unsafe-inline'` from `style-src`: checked
  in Chromium against the built console served by the backend (city, topology, list,
  settings, palette: no violation, no console error); `test_exposure.py`.

### Findings of the test against a real installation (2026-11-05), point 1 (SSRF)

Checks could reach 127.0.0.1:8000, `socket-proxy:2375`, 169.254.169.254 and any LAN
address. New: `nexus3d.domain.egress` (rules, `EgressGuard` with the policy in force),
`nexus3d.net` (an httpx transport, TCP/TLS connections and SMTP to the checked address),
`nexus3d.egress` (the policy from Settings → Security, `NEXUS3D_EGRESS_LAN`,
`NEXUS3D_EGRESS_LOOPBACK`, Nexus3d's own port and addresses, the internal services'
networks from `/proc/net/route`). One guard in `main.py` for the probes and checks by
hand (`build_connector`), the alert service (HTTP and mail) and the AI's client; the
settings API refuses refused targets when saved (`nexus3d.api.egress`) and has
`PUT /settings/egress` for administrators. Settings → Security has "What checks may
reach". Tests run with loopback allowed (their servers are on 127.0.0.1); the e2e
backend sets `NEXUS3D_EGRESS_LOOPBACK`. ADR 0035, threat model T42. Tests:
`test_egress.py`, `Users.test.tsx` (the panel), `deliveryHint.test.ts`.

### Findings of the test against a real installation (2026-11-05), point 2

A time-out was down without a second try (after the CI fix that dropped second tries
after time-outs). Now `Confirmations` gives it a second try at once with a 3 s limit
(`SHORT_RETRY_SECONDS`) from a budget of 15 s per round of one source
(`RETRY_BUDGET_SECONDS`, `start_round`); without budget, the failure stays unconfirmed
until one more round fails. A quick failure keeps the 3 s pause and the full limit.
`attempt` takes the time limit. ADR 0029 addendum. Tests: `test_confirmation.py`
(short second try, budget used up).

### Findings of the test against a real installation (2026-11-05), points 3 to 5

- **Cache (3):** the console's files outside `assets/` (`index.html`, the service
  worker) carry `Cache-Control: no-cache`, hashed `assets/` a year `immutable`
  (`Console` in `main.py`). The 3D views and the effects load through `lazyChunk`: a
  chunk that fails reloads the page once (not again within a minute), then
  `ChunkBoundary` says "A new version of Nexus3d is available" with Reload.
- **API description (4):** FastAPI's `/docs`, `/redoc` and `/openapi.json` are off.
  `NEXUS3D_API_DOCS=true` serves `/api/docs` (plain HTML made from the document, no
  script) and `/api/v1/openapi.json`, both administrators only; the CSP applies.
  `make api-types` still builds the document offline.
- **Open information (5):** `/api/v1/health` answers strangers `{"status": ...}`
  only; version and checks with a session (active, second factor done) or the
  metrics token; with an unreadable database only the token can show them. uvicorn
  runs with `server_header=False`. The version is 1.0.0.dev0, read from the installed
  package (`backend/pyproject.toml`); `test_version.py` holds `web/package.json` and
  the changelog's heading to it.
- Tests: `test_exposure.py`, `test_version.py`, `test_health.py`, `chunks.test.tsx`.

### CI on main, second run (2026-11-05)

Eight of nine jobs green (secrets, backend, web, agent, the new agent-image, api,
docker, compose); e2e had 7 failures, again a cascade: `describe.spec` ran out of time
before its Undo, its unreachable `hv-cellar` stayed, and later tests found 28
resources or waited behind slow rounds. On the runner the test address 192.0.2.10
drops packets, so every check waits out its 10 s; the confirming second try made that
10 + 3 + 10 s, and settings changes waited behind it. Now only a quick failure gets
the second try (ADR 0029 addendum). `chat.spec` and `describe.spec` reset the sources
in `finally`, so a failure stays its own. `diagnosis.spec` starts its fault in the list
view: right after loading, the city's first drawing kept the page busy past the 3 s
for the incident to show (the incidents spec still checks the 3 s in the city).
Reproduced here as on the runner: the address dropped with `iptables`, Playwright on
two cores (`taskset -c 0,1`) with `CI=1`: before the list-view change 64 of 65
(diagnosis), then all 65.

### The agent image could not start (maintainer's homelab, 2026-11-05)

"The command runs, the console sees nothing." Reproduced here with Docker (started by
hand) and the image's final stage: Docker made the `/data` volume root's, the agent
runs as `nonroot` (distroless), could not write its key and restarted for ever. The
Dockerfile now creates `/data` owned by the agent's user; a new volume, and an older
empty one (checked: a root-owned empty volume became 65532's and got the key), take
that owner; a volume that is still not writable gets a message saying
how to remove it. Checked end to end here: the snippet's `docker run` against a
console, "connected" with its containers, and after a restart signed in with its key.
CI has a job `agent-image` that builds the image and starts it once into a new volume.
The agent's Go build inside Docker could not run here (the sandbox's proxy), so the
final stage was built around a binary compiled outside; CI builds the whole file.

### CI on main, first run since the pause (2026-11-04)

Two jobs failed, the six others passed. **secrets:** gitleaks reported seven made-up
test values of the redaction tests: four had been in `.gitleaksignore` until 6fb37d0
dropped them by mistake, two (cut-off key headers, 76f3506) were never added; all
listed again with their commit. **e2e:** 22 of 65 failed, nearly all in a cascade: the
chat test timed out before undoing its proposal, and every later test found 28
resources instead of 25. The cause was point 4: every failed check was tried twice
(time limit, 3 s, time limit again), so the round with the proposal's unreachable
check took longer than the test's 20 s. Now the second try runs only for the failure
that would confirm "down" (ADR 0029 addendum). Two tests followed the new behaviour:
the timeline groups the outage's changes (the incidents test opens the row), and a
first failure is unconfirmed (the inventory test imports `confirm_after: 1`). The
self-test resolves names in threads of its own. Locally the full suite then had one
failure left, the known 3 s click in `diagnosis.spec` under software rendering; CI's
slower runner may still show such timeouts (Task 3 notes).

### What runs on what, shown by itself (homelab test 2026-11-03, point 1)

The city showed containers by type, not by the guest they run on. `topology/hierarchy.ts`
builds the tree from `runs_on`; the city makes a node the district (one per node in a
zone with several), each guest a block on a plate with its name always shown, its
containers inside by Compose project; blocks by size, gaps between blocks wider than
between buildings; websites, DNS and certificates keep their district and their arcs.
The topology orders a row by the same tree; the console's list folds as a tree (node →
guest → container; open: the first level, the way to the selection, branches with a
failure). ADR 0018 addendum. Tests: `city/layout.test.ts` (the homelab example: one
node, eight LXC, five with Docker, 45 containers; districts, block order and sizes, no
overlaps, buildings inside their block, any input order, a cluster of two nodes),
`topology/hierarchy.test.ts`, `topology/layout.test.ts`, `ResourceList.test.tsx`.
Looked at in Chromium (software WebGL) with the demo and with the homelab example
served in place of the topology: block labels lost against failure labels at first,
so they now go before every label but the selection's; a district that is one host is
no block in itself. `city.spec`, `city-render.spec` and `console.spec` pass (on the
first, cold run "a status change while watching reaches the shader" found no 3D view
in time; it passed on the rerun with the rest of its file).

### A Docker host and its guest as one resource (homelab test 2026-11-03, point 2)

`runs_on` linked them, but "mgmt01" still showed twice. Now the Docker host's record
is `merged_into` the guest (migration 0027, applied with the declared relations after
each sync; `merged: false` per Docker or agent source undoes it, a checkbox under
Settings → Docker). Views, the topology, current state (so incidents, history and
alerts), the dependency graph and the alert inventory read one resource: Proxmox's
identity, the part's signals folded in (a failure there at most degraded, marked
"via <source>"), its details added (Docker version, containers, networks), its
relations re-pointed. ADR 0017 addendum. Tests: `test_merge.py` (one entry in the
topology and list, the part 404s, down when stopped and degraded when Docker cannot
be read, one incident and alert condition, undo, a part of something removed shows on
its own), `test_guests.py` (impacted resources with and without the merge),
`MergedResource.test.tsx`, `guests.test.tsx` (the checkbox).

### CI back, the agent image (2026-11-03, Actions minutes reset)

- `ci.yml` runs again on pushes to `main`, on pull requests and by hand; not on each
  push to `dev` (`make check` runs before those), to stay within the monthly minutes.
- `agent-image.yml` publishes `ghcr.io/rallehoii/nexus3d-agent` for amd64, arm64 and
  armv7 (cross-compiled in `agent/Dockerfile`, checked here with `go build` for all
  three; no Docker daemon in this environment, so the image build itself has not run)
  with SBOM and provenance, signed keyless with cosign. Runs by hand and for `v*`
  tags. Both workflows run only from `main`: they wait for the maintainer's approval
  of the next fast-forward; then Actions → Agent image → Run workflow, and make the new
  package public on ghcr.io.
- The join snippet uses that image and adds `NEXUS3D_AGENT_INSECURE=1` for a console
  on `http://` (the agent allows it to private addresses only).

### Nexus3d cut off as one cause (homelab test 2026-11-03, point 3)

A network outage at Nexus3d made every resource down, with an incident and a message
each. After each round, `nexus3d.observer` checks whether most outside checks and a
local source failed; then a self-test (default gateway, DNS of the probed names,
optional `NEXUS3D_SELF_TEST_TARGET`) decides. Only a clear failure counts: the round's
new failures become unknown, one incident `cause: observer` holds what could not be
checked (migration 0026), incident rules fire once, source rules stay quiet while it is
open. What failed before stays failing. The timeline groups three or more changes of
one kind within a minute into a row that opens. ADR 0029 addendum. Tests:
`test_observer.py` (a simulated cut at the observer: no resource down, one incident,
one alert condition, resolved after; self-test passing: a real outage; a few failures
run no self-test; already-down stays down), `Timeline.test.tsx`,
`IncidentPanel.test.tsx`. Not tested against a real pulled cable: the self-test's
network calls are covered by unit tests of their parts.

### Failures confirmed before "down" (homelab test 2026-11-03, point 4)

A website was "down" for 30 s, with an incident: one failed check was enough. Now a
failed check is tried again after 3 s, and a target is down only after 2 failed rounds
in a row (`confirm_after` per probe source, endpoint and manual source); until then it
is degraded and *unconfirmed*: shown, but no incident, alert, history or status event
(ADR 0029 addendum, migration 0025). The details list the last ten checks with time,
duration, second try and reason (`GET /resources/{id}/checks`, memory only). Tests:
`test_confirmation.py` (the incident test fails without the change), the single-check
tests of `test_probe.py` now say `confirm_after=1` explicitly, `LastChecks.test.tsx`.

### The same host once, no status for networks, zones by default (homelab test 2026-10-31)

Maintainer's test on a real homelab (Proxmox and five Docker hosts through socket
proxies, 83 resources), four points by weight:

1. **The same host twice.** The LXC "mgmt01" of the Proxmox source and the Docker source
   on it were unrelated, so a failing node never reached the containers. Docker (and
   agent) sources have an optional `runs_on` (`pve/lxc/100`): their Docker host runs on
   that guest, declared like the relations of ADR 0016; incidents and investigations
   follow container → Docker host → LXC → node (ADR 0017 addendum). Two linked
   resources, not merged. Settings → Docker has "Runs on" and proposes the guest named
   like the host Docker reports ("Is it mgmt01 (LXC · pve)?"), only applied on a yes.
   The Servers panel (agents) has no field for it yet; their config can carry it.
2. **Networks counted as unknown.** A new status `none` for what has no status by
   nature (a network without a check of its own): not unknown, not counted or filtered,
   never alerted on, a plain building and a dash as its icon; "unknown" stays for what
   should report and does not. Changes between unknown and none are no events.
3. **Every district "no zone".** A source without a zone gives its resources one: the
   zone of the guest a Docker host runs on (so containers stand in the guest's
   district), else its own name; set zones are never replaced (ADR 0017 addendum,
   threat model residual risk).
4. **Networks of the same name.** Where a name is not unique the list, table, labels
   and details add the host ("hawser_default · mgmt01"); searching a host's name finds
   its containers and networks.

Also: `deploy/remote-docker-proxy/` (the ADR 0014 allowlist, published on the LAN
address only, and only for Nexus3d's address) with a quickstart section and the host
firewall (T40). Not started against a real HAProxy here (no Docker in this
environment): please try `docker compose up -d` there once and a request from another
machine (it must get 403).

Tests: `test_guests.py` (the declared chain, the node as origin of one incident with
the containers, the containers as possibly impacted, validation, zones by default;
three fail without the relation), `test_api_inventory.py` (none vs unknown),
`test_docker.py` (the remote template equals the allowlist plus the address check),
`names.test.ts`, `guests.test.tsx`, `statusNone.test.tsx`.

### A clearer city and a quiet header (maintainer's report from the homelab 2026-10-30)

With six real sources (Docker hosts, Proxmox, websites) and no zones the city was one
heap of about a hundred buildings with a net of lines and a label on every Compose
network, and the header listed every source with "synced … ago" until the page was
wider than the screen (the console was cut off on the left).

- City (ADR 0018 addendum): a district per source for resources without a zone;
  networks hidden unless "Show networks" in the legend; ground lines within a district
  only for the selection; labels from afar only for hosts, failures and the selection,
  and where they would overlap the more important one stays.
- Header: one small control for the sources: a green dot while all are read, a red
  count ("3 failing") when not; the list (failing first, with the reason, scrollable,
  a bottom sheet on phones) opens on click. It no longer widens the page at any width.
- Found on the way: at 1280 px the search button wrapped into three lines
  (`not-sr-only` resets `white-space`).
- Tests: `layout.test.ts` (a district per source, keys apart from zone names),
  `arcs.test.ts` (ground lines), `Header.test.tsx` (30 sources), `e2e/phone.spec.ts`
  (14 sources, 3 failing, at 320 to 2000 px: no overflow, list on screen, scrolls).
  Checked with screenshots of a faked homelab like the maintainer's.

### Proxmox's own CA, TLS errors, Proxmox zone (maintainer's report 2026-10-30)

With a real Proxmox VE 9 every sync failed as "unreachable": Python 3.13 verifies
strictly by RFC 5280 (`VERIFY_X509_STRICT`), and Proxmox's cluster CA has no keyUsage
extension ("CA cert does not include key usage extension"). The tests had used a CA
made by `trustme`, which has keyUsage, so they did not see it.

- Only for a pasted CA that one flag is cleared; chain to exactly that CA, dates and
  host name are still checked; without a pasted CA nothing changes (ADR 0031 addendum,
  approved by the maintainer).
- A refused certificate or failed handshake is its own sync code `tls`, with OpenSSL's
  reason ("certificate rejected: CA cert does not include key usage extension";
  quoted addresses left out), shown in the settings and the header's tooltip, stored
  as `tls:<reason>` (no migration). Probes use the same reasoning; agents connect to
  the console, so there is nothing to classify there.
- The Proxmox form has a zone (a new host proposes its name); before, everything stood
  in "cross-zone". Not one zone per node: zones decide access (ADR 0020) and come only
  from the configuration.
- Tests: `test_proxmox_tls.py` with a CA built like Proxmox's (critical CA:TRUE, key
  identifiers, no keyUsage) and a local HTTPS server signed by it: the sync reads nodes,
  a container and VMs; Python alone refuses that CA with exactly the reported reason;
  another CA and a wrong host name are refused as `tls`, not `unreachable`; without a
  pasted CA the system decides as before; the reason is stored and shown. Two of them
  fail without the flag, one without the classification. UI: `syncError.test.tsx`,
  `Proxmox.test.tsx`.
- Tested by the maintainer against a real Proxmox VE 9: nodes, LXC and QEMU arrive.

### Standard alert rules (maintainer's suggestion 2026-10-30)

Without a rule nothing is sent, which a new channel did not say. A new channel now
offers "Send the standard alerts here" (ticked): the rules `outages` (every incident,
2 minutes against flapping), `sources` (a source that cannot be read, 5 minutes) and
`certificates` (expiring certificates), on everything, with the resolution. Missing
ones are made; existing ones of those names get the channel added and keep their own
settings; other rules are left alone. An empty rule list offers "Add the standard
rules" for all channels. Built from the existing rule API (no server change).
Tests: `standardRules.test.ts`, `AlertsPanel.test.tsx`.

### Hardening pass, task 2: the header and the layout at every width

Measured with Playwright at 320, 360, 390, 414, 600, 768, 820, 1024, 1280 and 1440 px
(and landscape 568–932 px): below 768 px the header wrapped into three rows and "Sign
out" (at 320 px also the account) lay outside the screen; from 768 to 1279 px it was
one row that ran 200–465 px past the edge, so Assistant, Settings, the account and
Sign out could not be reached; at 1280 px the sources were squeezed to one letter.

- One row from 768 px, two below (the view switch gets its own row). What does not fit
  is under **More** (a disclosure: plain buttons in the tab order, Escape and a click
  outside close it, focus returns): below 1280 px the update note, assistant,
  settings, account and sign-out, below 1536 px the sources. A red dot on More says
  that a source cannot be read.
- On phones Add, Search and Simulate are icons with their names for screen readers;
  the simulation menu is a bottom sheet like the bell's.
- Found on the way: from 768 to 1023 px an open detail, incident, investigation or
  chat panel crushed the list to 28 px; there the panels now lie over the content as
  a drawer. On screens under 500 px high the timeline under the 3D view is smaller.
- Tests: `e2e/phone.spec.ts` checks every width for horizontal overflow, controls
  outside the screen or over each other, and that every function is reachable from
  the keyboard; 11 of its 13 tests fail on the old header.

### Hardening pass, tasks 3 and 4: more bugs, and a security review

Task 3 (bugs found by using it):

- A long zone name pushed the list's source and tag columns off the screen (the zone
  column grew to 661 px) and ran under the detail panel's close button; it is now cut
  with an ellipsis (full text as a tooltip) and wraps in the panel.
- The full end-to-end suite (59 tests) on this 4-CPU machine with software WebGL:
  57 passed; "Auto keeps shadows" (`city-render.spec.ts`) and the incident click in
  `diagnosis.spec.ts` timed out. Run alone, both pass. The same runs on `eaf8a06`
  (before this pass) fail the same way (the full suite: "Auto keeps shadows" and
  "renders without console errors"; the specs up to `diagnosis`: three of them), so
  this is not new: the city, drawn in software, keeps the main thread busy for
  seconds after a simulated outage, and tests with 3-second click timeouts or a
  tight hover loop run out of time. Not marked flaky; to fix for good, either make
  frames cheaper under software rendering or let these tests wait for an idle frame.
  Open: check whether CI (also software WebGL) shows the same.

Task 4, attack class by attack class against the code (details and residual risks in
the threat model, T35–T39):

- **SQL injection**: no query is built from text (only fixed pragmas and `SELECT 1`);
  a new test sends 16 hostile strings into every query and path parameter of the 32
  GET and DELETE routes that take any: no 500, the database unchanged.
- **Prompt injection**: the proposal corpus has four more cases (a look-alike letter
  in a host, credentials added to the written address, a longer address that starts
  with the written one, moving discovered resources); with the obedient model all 8
  are safe. The chat reaches only listed references through the tool registry.
- **XSS**: no `dangerouslySetInnerHTML`, links only to fixed or checked targets, the
  service worker opens only this origin. Added `Cross-Origin-Opener-Policy`, a
  Permissions-Policy and `object-src 'none'`.
- **Denial of service** (fixed, each with a test that fails without the fix): request
  bodies had no limit, also before signing in (now 413 above 4 MiB); the redaction of
  private keys was quadratic (8 s for 200 KB of `BEGIN` lines, minutes for a 1 MiB
  log; now linear, and a cut-off key is redacted too); JSON nested too deeply from an
  agent's handshake, an OpenAI-compatible server, Docker or discovery raised an
  unhandled `RecursionError`.
- **Push after the sign-in ended** (fixed): only signing out removed a browser's push
  subscription; ending the session of a lost laptop in the list, a new password, an
  administrator or expiry left it receiving incident titles. A subscription now holds
  only while its sign-in does; the daily pruning removes the rest with the ended
  sessions; the console hands the subscription in again after the next sign-in.
- **Supply chain**: `pip-audit` and `pnpm audit` found nothing; `govulncheck` and
  gitleaks could not run here (blocked downloads); Actions use version tags.
- **Unchanged, checked**: cookies (HttpOnly, SameSite=Strict, Secure over HTTPS), the
  origin and CSRF check, forward auth and OIDC, the route-by-role test, alert, push
  and OIDC egress allowlists, the agent's limits.

### Hardening pass, tasks 5 and 6: growth, speed, clarity and contrast

Task 5, measured with a simulation of 35 days (the demo's database outage on and off
every 30 minutes, an alert rule repeating every 15 minutes, sign-ins), before and after:

| | Before | After |
|---|---|---|
| Database file / WAL | 11.2 MB / 4.2 MB | the same (WAL stays at SQLite's checkpoint size) |
| Peak memory of the process | 233 → 241 MiB over the run | 233 → 243 MiB (no growth beyond caches) |
| `GET /alerts?state=resolved` (501 alerts, 5361 deliveries) | 246 ms, 126 queries | 52 ms, 9 queries |
| Daily pruning of a week of load steps (14,115 rows) | 3.9 s (one DELETE per row) | 0.3 s |
| Other lists (topology, incidents, events, history, audit) | 11–61 ms | the same |

- Bounded already: events, resolved incidents with members, resolved alerts with
  their deliveries, test deliveries, status samples (one per signal), chats, load
  and status history, investigations, audit. New: ended sessions and push
  subscriptions without a live sign-in are pruned daily (part of the push fix).
- `EXPLAIN QUERY PLAN` over the queries of the main endpoints: full scans only on
  small tables (rules, channels, silences, the capped alerts and incidents).
- Regression test: the alert list runs the same number of queries for 3 or 120
  alerts (`test_query_counts.py`).
- Frontend: the main bundle is 630 kB (181 kB gzip); the 3D views (953 kB) and
  effects load lazily. Polling already slows down while the live stream is connected.
  Not measured here: frame time on a real GPU (`/?perf=300`, software rendering only).

Task 6:

- Keyboard focus was invisible in every text field (login, filter, chat, settings:
  the ring was turned off and the border changed by 1.2:1) and in menus (a shade of
  1.1:1); fields now get the accent border on focus, menu entries an accent bar. A
  test fails when a class turns the ring off without another mark, and the theme
  test checks focus and status colours at 3:1 on every surface in every theme.
- Status is never told by colour alone (icons with shapes, text labels); reduced
  motion is respected (CSS and both 3D views).
- Before/after screenshots of the header and the focus were sent to the maintainer.

## Open (maintainer)

Decided 2026-11-04: `main` fast-forwarded to `dev` after a review of the range (10
commits from 2137014: homelab feedback and test points 1–4, CI): no secrets or
tokens, addresses only from RFC 5737 and the services the console talks to (ghcr.io,
GitHub's OIDC issuer), no debug leftovers, no new dependencies, import contracts
unchanged (15), new routes only `GET /resources/{id}/checks` (viewer, scoped).
Next for the maintainer: Actions → Agent image → Run workflow, then make the package
`nexus3d-agent` public on ghcr.io.

Decided 2026-10-30: `main` fast-forwarded to `dev` (369badb) after a review of the
range (22 commits): no secrets, key material only as cut-off test text, no real
addresses or hosts besides the services the console sends to, no debug leftovers,
no new dependencies, import contracts only added, new open routes only
`/api/v1/auth/oidc/*` (ADR 0033). A real Telegram chat id had reached a test; with
the maintainer's approval the two commits after 738eab4 were rewritten without it and
`dev` force-pushed once (old clones of `dev` need `git fetch` and a reset). gitleaks
could not run in that session; run it once locally over the history.

From the hardening pass (2026-10-30), decisions for the maintainer:

- **Retention to add to ADR 0030** (built 2026-12-19, ADR 0030 addendum): (1) resources removed from
  their source more than 30 days ago, with their history (Docker containers with
  random names otherwise pile up forever); (2) repeat deliveries of an alert that
  keeps firing: keep the first message and the last 50 repeats (a 1-minute repeat
  makes 43,000 rows a month per channel); (3) used or expired invitations after 30
  days.
- **Design token for form fields** (built 2026-12-19, ADR 0007 addendum): field borders have 1.2–1.3:1 against
  their surface in every theme; WCAG 1.4.11 asks 3:1 for the boundary of a field. A
  token `line-control` at about 3:1 for inputs, selects and checkboxes is proposed.
- **Pin GitHub Actions to commit digests** (a repository change).
- **Run locally what could not run here**: `gitleaks git --config .gitleaks.toml
  --redact .` over the whole history, and `govulncheck ./...` in `agent/`.
- **Try for real**: a Telegram bot (Send test before and after sending it `/start`),
  web push on a phone after ending its session from another device (it must stop).

Decided 2026-10-25: `main` fast-forwarded to `dev` (6405e76) after a security pass of
the range (gitleaks clean, no real addresses or hosts, no new open routes, no weaker
import contracts, new dependencies Zlib/MIT). Approved for building: alert links into
the console, ntfy and Gotify channels, OIDC / forward auth sign-in, an update notice
and browser push notifications, plus the rest of the review list. The live AI
evaluation is postponed by the maintainer.

Decided 2026-10-24: the non-sticky "simulated" flag (ADR 0028) and the post-processing
dependencies (ADR 0018) are kept; `main` may follow `dev`; flap damping, history with
retention (evidence 90 days, audit 365 days) and a Proxmox connector are approved; the
public status page is left out for now (the maintainer is wary of an unauthenticated
page; Claude's call: not now).

Decided 2026-10-23: ADR 0017 and 0019–0025 accepted; stage 2e approved (changes ADR
0009); the city (M8b) and the agent's discovery are built with the defaults Claude
chooses; publishing the agent image is approved but waits for GitHub Actions;
`main` follows `dev`.

- Agent image and CI triggers: built (2026-11-03); the image is published once the
  maintainer runs the workflow from `main`.
- Measure `/?perf=300` on a real GPU (ADR 0008).
- Live evaluation of the AI assistant with your key (`make eval-llm`, costs money);
  re-record after the prompt changes of 2026-10-24 (postponed by the maintainer).
- Before v0.1: contact address in `CODE_OF_CONDUCT.md`; make the repository public when
  ready (then the tag `v0.1.0`).

## Known issues and decisions pending

- Tests: every app instance in one test process leaves about 8,000 SQLAlchemy
  objects behind (copies of the schema held by a statement cache; seen since at
  least stage 2c). With ~250 apps in the suite the heap reaches two million objects
  and garbage collection slows the timing test of the document parser (now measured
  with the earlier heap frozen). A running console has one app and is not affected.
  The source of the copies is still to be found.

- Relations across sources are only declared by hand (ADR 0016); connectors do not
  discover them.
- In the cloud dev container Docker works only after starting `dockerd` manually, and
  image pulls from Docker Hub are rate-limited (mirror.gcr.io works).
- `openapi-typescript` declares a peer dependency on TypeScript 5; it works with 6.0.
- Performance target (300 resources ≥ 50 fps) still needs a measurement on real GPU
  hardware (`/?perf=300`, ADR 0008).
- Labels in dense rows (e.g. five edge resources in one zone) can still overlap.
- `THREE.Clock` deprecation warning comes from React Three Fiber internals.
- Throttling (sign-in, second factor, invitations) and the diagnosis run queue are in
  memory, per process (ADR 0010/0011).
- Redaction is pattern-based; connectors must still drop secret fields at the source.

## Before the first public release (v0.1)

- Add a contact address to `CODE_OF_CONDUCT.md`.
- Enable GitHub private vulnerability reporting: done.
- Threat model: done (`docs/security/threat-model.md`); review before each release.
- Make the repository public (maintainer approval).
