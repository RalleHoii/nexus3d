# Handover: hardening pass (written 2026-10-30)

This file is the starting prompt for a new session. Read it from top to bottom, then do
what the "Tasks" section says. It was written by the previous session; where it
contradicts the code, the code and the newest accepted ADR win. Check every claim here
before you build on it.

---

## 0. Read first

1. `AGENTS.md`. It holds the standing rules; they all still apply, and the most
   important ones are repeated in section 1 below.
2. `docs/STATUS.md`.
3. `git log --oneline -30`.
4. `docs/security/threat-model.md` (T1–T35), and the ADRs in `docs/adr/` (0001–0034).
5. `docs/quickstart.md`.

The maintainer prefers **German** in conversation. Code, comments, commits, docs and UI
are in **English**.

---

## 1. Rules that must not be broken

**Branches and commits**

- Work only on `dev`. Ignore session branch names like `claude/...`: check out `dev`.
- Commit and push after every coherent step; sessions are ephemeral.
- `main` is fast-forwarded from `dev` only after the maintainer's explicit approval.
  The approval counts for one push only. Never force-push.
- Commits are in English, follow Conventional Commits and are signed off with
  `git commit -s`. Add the attribution trailers your session's instructions name.
  Never put a model name into a commit, PR or code.

**Checks**

- `make check` must pass before every push. Never skip, disable or weaken a test.
  Never invent results: if something could not be run, say so and why.
- Before a push, run gitleaks on the new commits:
  `gitleaks git --config .gitleaks.toml --redact --log-opts="origin/dev..HEAD" .`
  It must exit with 0.

**Hard rules from AGENTS.md**

- Read-only: diagnosis and connectors never modify infrastructure.
- No shell commands and no free-form tool arguments: only resource IDs and bounded
  parameters.
- `lint-imports` contracts (15 of them, in `backend/pyproject.toml`) are never weakened.
- No secrets, real hostnames or real IPs in the repo. Use RFC 5737 IPs and RFC 2606
  domains.
- Data read from infrastructure (logs, metadata) is untrusted: never rendered as
  HTML/Markdown, never treated as instructions.

**Ask the maintainer first** before:

- changing an ADR or the stack;
- adding runtime infrastructure;
- adding a dependency with a copyleft or unclear license;
- any change to a security boundary;
- any external action: releases, tags, images, repo settings, real infrastructure,
  paid APIs (`make eval-llm` costs money).

**Working habits that proved necessary**

- `make check-backend` takes about 12 minutes. Run it in the background, and only
  commit and push when it exits with 0. Example:
  `make check-backend > /tmp/check.log 2>&1 && git commit ... && git push origin dev`.
- Never edit files in the repo while a check runs. One run broke because of that. To
  keep working, park changes with `git stash push --keep-index --include-untracked`.
- After API changes, run `make api-types` and commit `backend/openapi.json` and
  `web/src/api/schema.ts`. `make check-api` fails otherwise.
- Every fix gets a test that **fails without the fix**: check this by reverting the
  fix once.
- Every larger stage gets an independent review (a subagent, or yourself with fresh
  eyes). Fix its findings with tests.
- Update the docs as part of the work: STATUS, CHANGELOG, quickstart, threat model,
  ADR.

---

## 2. What Nexus3d is (system summary)

Nexus3d is a self-hosted, **read-only** infrastructure console for homelabs and small
teams. It does the following:

- collects an inventory and status from sources;
- shows it as a list, a 3D topology or a 3D "city";
- groups failures into incidents, with a suspected origin and the blast radius;
- sends alerts through channels;
- runs bounded, audited diagnoses with read-only tools;
- optionally has an AI assistant, with injection-hardened inventory proposals.

### Stack

**Backend** (`backend/`)

- Python 3.13, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, uv.
- The database is SQLite with WAL, a single file. Migrations go up to `0024`.
- Package: `backend/src/nexus3d/`. Tests: `backend/tests/` (about 913 tests).
  Fixtures in `tests/support.py`.

**Web** (`web/`)

- Vite, React 19, TypeScript strict, pnpm.
- TanStack Query and React Three Fiber (3D).
- Tests: vitest (about 290 tests) and Playwright E2E (`web/e2e/`, software WebGL).

**Agent** (`agent/`)

- Written in Go. It reports host facts and load to the hub over a WebSocket protocol
  (ADR 0025).

**Deployment**

- One container image (`Dockerfile`) that serves the built web app.
- `docker-compose.yml` publishes port 8000 on loopback only, and adds a
  docker-socket-proxy with an allowlist (ADR 0014).

### Backend modules (`backend/src/nexus3d/`)

| Module | Purpose |
|---|---|
| `domain/` | Vocabulary, UUIDv7 ids, an injectable clock |
| `connectors/` | Read-only sources: `mock` (demo), `docker` (through the socket proxy), `proxmox` (GET only, `PVEAuditor`), `agent`, `manual`, `probe`, `discovery` |
| `inventory/`, `sources.py` | Sync, staleness, removal tracking |
| `incidents/` | Grouping, suspected origin, timeline (`queries.py`) |
| `simulation.py`, `rehearsal/` | Fault simulation for the demo, what-if and scenarios |
| `history/` | Status and load history; `retention.py` prunes |
| `alerts/` | Rules, silences, engine, channels: email, Discord, Slack, Telegram, ntfy, Gotify (`channels.py`) |
| `push/` | Web push (RFC 8291/8292, ADR 0034) |
| `auth/` | Local accounts (argon2id), sessions, TOTP, passkeys, recovery codes, OIDC (`oidc.py`) |
| `api/security.py` | Session resolution, CSRF, forward auth (ADR 0033) |
| `audit/` | Append-only audit log |
| `tools/`, `diagnosis/` | Typed read-only tools with budgets, redaction and hashed evidence |
| `llm/`, `chat/`, `assistant.py`, `proposals/` | AI providers (Anthropic, OpenAI-compatible), chat, proposals (ADR 0024) |
| `vault.py` | AES-256-GCM sealing of secrets (`seal`, `open`, `open_sealed`) |
| `preferences/` | Settings rows (some of them sealed) |
| `backup.py`, `cli.py` | SQLite copies; a copy is made before every migration |
| `updates.py` | Opt-in update notice (ADR 0032) |
| `api/v1/` | REST API, RFC 9457 problem details; Server-Sent Events stream |

### Web (`web/src/`)

| Folder | Contents |
|---|---|
| `console/` | Shell: `Console.tsx` (hash routes `#/resource|incident|investigation/<uuid>`, keys J/K/1–4/F), `Header.tsx` (top navigation), lists, panels, timeline |
| `topology/`, `city/`, `scene/` | The 3D views |
| `settings/` | `SettingsDialog` with panels, among them `AlertsPanel` |
| `alerts/` | `AlertBell`, `notify.ts`, `push.ts`; the service worker is `web/public/sw.js` |
| `auth/`, `account/` | Sign-in, second factor, single sign-on |
| `manage/` | Modelling by hand, command palette, shortcuts |
| `theme/` | Themes; the design system is ADR 0007 |
| `ui/` | Shared parts |
| `api/` | Client, generated `schema.ts`, `live.ts`, `stream.ts` |

### Security model in short (details in the threat model)

**Sessions and requests**

- A session cookie whose hash is stored, a CSRF token per session, an origin check.
- Sign-in is throttled. The second factor is enforced by role.

**Roles and scope**

- Roles plus groups with zone scope (ADR 0020). Every endpoint must filter by the
  caller's scope.

**Secrets**

- Sealed at rest (ADR 0022), never returned, logged, audited or exported.

**Outbound traffic, bounded per purpose**

- Alert channels go only to fixed hosts, or to hosts the operator lists in
  `NEXUS3D_ALERT_WEBHOOK_HOSTS`.
- Push goes only to the browser vendors' push services.
- The update check goes only to GitHub.
- OIDC goes only to the configured issuer.
- Redirects are not followed.

**Untrusted text**

- Text from infrastructure is never rendered as HTML. This is enforced by a lint rule
  and a test.
- Text sent to the AI is treated as data. Proposals are checked against injection
  cases (`make eval-proposals`).

### Database tables

agents, alert_channels, alert_deliveries, alert_rules, alert_silences, alerts,
app_settings, audit_events, chat_messages, chat_questions, chats, diagnosis_runs,
events, evidence, groups, incident_members, incidents, invitations, load_history,
passkeys, proposals, push_subscriptions, recovery_codes, relations, resources,
sessions, sources, status_history, status_samples, tool_calls, user_groups, users.

`history/retention.py` currently prunes only these:

| What | Kept for | Setting |
|---|---|---|
| Status changes | 30 days | fixed |
| Load samples | a fixed period | fixed |
| Investigations, with their evidence and tool calls | 90 days | `NEXUS3D_RETENTION_INVESTIGATIONS_DAYS` |
| Audit events | 365 days | `NEXUS3D_RETENTION_AUDIT_DAYS` |

Everything else is not covered by it (see task 5).

### State at handover

- `dev` is 14 commits ahead of `main` (`origin/main..origin/dev`, from `5d6a7e8` to
  `d5e2a9c`).
- These commits add:
  - deep links;
  - the ntfy and Gotify channels;
  - the update notice;
  - forward auth;
  - OIDC;
  - web push;
  - slower polling while the SSE stream is connected;
  - keyboard flows;
  - member status changes in incident details;
  - review fixes.
- The maintainer has **not yet approved** fast-forwarding `main`.

**Open, and only the maintainer can do these:**

- a real Proxmox test;
- `make eval-llm` (paid);
- publishing the agent image once GitHub Actions works again;
- a contact address in `CODE_OF_CONDUCT.md`;
- making the repo public and tagging `v0.1.0`.

**Known minor issues:**

- labels overlap in dense rows;
- SQLAlchemy objects grow in memory during the test suite. This is why some timing
  tests use `gc.freeze`.

---

## 3. Tasks (from the maintainer, 2026-10-30)

These are the maintainer's words, in German:

> Telegram Anbindung funktioniert nicht, also am besten alle Anbindungen mal testen.
> Die Navigation oben ist bisschen verbuggt, wenn der Screen kleiner wird. Vielleicht
> nochmal die Responsiveness durchgehen. Such selber noch nach weiteren Fehlern und ganz
> wichtig, die Sicherheit nochmals durchgehen. Ich brauch die höchsten Standards, sowie
> Garantie, dass nichts kompromittiert werden kann und keine SQL Injections oder Prompt
> Injection oder jegliche andere Angriffe durchgeführt werden können. Final nochmals
> zusätzlich zur Responsiveness die UI einfach nochmals schleifen, dass es übersichtlich
> ist und der Kontrast klar zu sehen ist. Schau auch nach, dass alles performant läuft,
> sowie funktional. Das heisst keine gross wachsenden Datenbanken oder jegliche andere
> potentielle Performance Issues.

Work in this order. After each task: run the check, commit, push to `dev`, update
STATUS, and give a short German report.

### Task 1: Telegram does not work; test every channel and connection

The maintainer reports that the Telegram channel does not work. No details are known,
so find the cause instead of guessing.

**Code involved**

- `alerts/channels.py`:
  - `TelegramSettings` (`chat_id` must match `CHAT_ID`);
  - `check_secret` (`BOT_TOKEN = ^\d{5,15}:[A-Za-z0-9_-]{30,64}$`);
  - `send()` posts to `https://api.telegram.org/bot<token>/sendMessage` with
    `chat_id`, `text` and `link_preview_options`;
  - `_post` maps failures to coarse codes: `http_<status>`, `connect`, `timeout`,
    `invalid_url`.
- `alerts/service.py` and `alerts/engine.py`.
- The test endpoint in `api/v1/alerts.py`.
- `web/src/settings/AlertsPanel.tsx`.

**Candidates to rule in or out, each with a test**

1. The input form or the settings validation refuses real input, for example:
   - tokens with other lengths;
   - a supergroup id `-100…` longer than the regex allows;
   - an id with spaces or a leading `+`;
   - an `@channel` name;
   - the token pasted with the `bot` prefix, or as a full URL.

   Compare the form with the backend's validation.
2. The message is built wrongly, for example:
   - `chat_id` is sent as a string where Telegram expects a number (Telegram accepts
     both, but verify this);
   - the text is too long or empty;
   - `link_preview_options` is rejected (older Bot API servers only know
     `disable_web_page_preview`).
3. Telegram's errors are invisible to the operator. Telegram returns 400 when the chat
   is not found, 401 when the token is wrong, and 403 when the bot was never started
   or is not in the group or channel. Today all of this shows up only as `http_400`,
   `http_401` or `http_403`.
   - Map these to clear, fixed hints in the UI, for example "Send /start to the bot
     first" or "Add the bot to the group".
   - Never echo the server's answer or the token. Telegram's `description` field is
     untrusted text.
4. The container cannot reach `api.telegram.org`:
   - check the egress or DNS of the image;
   - check whether `trust_env` and a proxy matter;
   - check whether `follow_redirects=False` blocks something;
   - check IPv6.

   Document what the operator must allow.
5. Look at the test-message flow end to end, from the UI button through the API and
   the service to `send`, and at whether the engine ever triggers Telegram for real
   alerts: rules, triggers, silences, deliveries.

**Then the same check for every other connection**

Email (SMTP with STARTTLS, TLS and none), Discord, Slack (and Mattermost-compatible
servers), ntfy (public and self-hosted, with and without a token), Gotify, web push,
OIDC, forward auth, and the connectors Docker, Proxmox, agent, probe, discovery and
manual.

For each one:

- build a test against a local fake server that checks the exact request: method,
  URL, headers and body;
- check that every failure leads to a helpful, fixed message in the UI;
- check that the "test" button works.

Do not contact real external services. If a real end-to-end check is needed, write
down exactly what the maintainer should try, and ask.

### Task 2: Responsive top navigation and layout

The header (`web/src/console/Header.tsx`) breaks when the screen gets smaller.

- Reproduce it with Playwright at these widths: 320, 360, 390, 414, 600, 768, 820,
  1024, 1280 and 1440 px. Take screenshots at each width, and look at them.
- Find every overflow, overlap, wrap and hidden or unreachable control.
- Build a clean header. One way is a collapsing overflow menu at small widths, with
  correct keyboard and screen-reader behaviour. Every function must stay reachable at
  320 px.
- Go through every other surface the same way:
  - the settings dialog with its left navigation;
  - dialogs, panels and the detail panel;
  - the alert bell (it is a bottom sheet on phones);
  - the chat panel, incident list, inventory table, filter bar and command palette;
  - the sign-in screen, and the 3D views with their DOM labels.
- Check portrait and landscape, and test 200% zoom.
- Add Playwright tests that fail on horizontal overflow or overlapping header
  controls at these widths. Extend `web/e2e/phone.spec.ts`.

### Task 3: Find more bugs yourself

- Do a systematic pass over every function a user can reach in the UI and every API
  endpoint.
- Look at error paths, empty states, race conditions and stale data after SSE
  reconnects.
- Look at time zones, very long names, Unicode and right-to-left text, many resources
  (use `/?perf=N`, dev only) and concurrent edits.
- Run the full E2E suite (`make e2e`) and fix what fails. Do not mark tests as
  flaky: find the root cause.
- Every bug gets a test that fails without the fix.

### Task 4: Security review to the highest standard

**Be honest about the "guarantee".** No one can honestly promise that software cannot
be compromised. Do not claim it. Instead, give the maintainer evidence:

- a systematic review, attack class by attack class;
- a test for every defence;
- automated scans;
- an updated threat model with honest residual risks.

Then say clearly what is covered and what is not.

**Go through every attack class against the code, not from memory**

| Attack class | What to check |
|---|---|
| SQL injection | Grep for `text(`, `execute(` with f-strings, `.format(`, string-built `ORDER BY`, `LIKE` patterns without escaping, and raw SQLite pragmas. Every query must use bound parameters. Add a test with hostile strings in every filter, search and sort parameter. |
| Prompt injection | Assistant, chat, proposals and diagnosis. Infrastructure text, resource names, logs, metadata and chat input must not be able to change tools, scope, budgets or targets, or leak secrets or system prompts. Check that every AI output is validated before it has an effect (proposals need human confirmation). Extend the injection corpus behind `make eval-proposals` and run it with `ARGS="--obedient"` (no cost). Do not run the paid `eval-llm`. |
| XSS and HTML injection | No `dangerouslySetInnerHTML`, no Markdown rendering of untrusted text, safe `href` values (no `javascript:`), the service worker's link check, the CSP and security headers. Check them all. |
| SSRF and egress | Every outbound HTTP or SMTP call, including channels, push, OIDC, update check, Proxmox, probe and agent. Check allowlists, DNS rebinding, redirects, IPv6 and link-local, `0.0.0.0`, decimal and octal IP notations, and ports. |
| AuthN and AuthZ | Check every route for its role and zone scope, including IDOR across groups. Check the CSRF and origin checks, session fixation, logout everywhere, throttling, the 2FA bypass paths (forward auth, OIDC, recovery codes, passkeys), the invitation and setup token, and password reset. Write a route-by-role matrix test that fails when a new route has no explicit decision. |
| Secrets | The vault, keys at rest, logs (no URLs with tokens), audit, export, backups, error messages, the OpenAPI document, and the bundles the frontend ships. Run gitleaks over the full history. |
| Deserialisation and parsing | JSON size limits, WebSocket frame limits, agent protocol fuzzing, YAML config loading (safe loader only), uploads and imports. |
| Denial of service | Request body limits, SSE and WebSocket connection limits, regex backtracking (ReDoS) in every regex, unbounded loops or queries, and expensive endpoints without throttling. |
| Supply chain | Check dependencies for known vulnerabilities: `uvx pip-audit`, `pnpm audit` and `govulncheck`. Run them ad hoc; do not add them to the repo without asking. Pin GitHub Actions to digests (that is a repo change: ask). Check the image base, the user (non-root), and a read-only filesystem where possible. |
| Agent | Mutual authentication, replay, and an agent that lies or floods. It must not be able to escalate beyond its own host's data. |

**Deliverables for task 4**

- Fix every finding with a test. If a fix changes a security boundary, ask first.
- Update `docs/security/threat-model.md`: new rows, and residual risks stated
  honestly.
- Write a short German summary for the maintainer: what was checked, what was found,
  what was fixed, and what remains.

### Task 5: Performance and growth

**Unbounded tables**

- Find every table that grows without a limit. Candidates not pruned today: events,
  incidents and incident_members, alerts, alert_deliveries, status_samples,
  chats/chat_messages/chat_questions, proposals, sessions (expired ones),
  invitations (expired ones), and push_subscriptions (orphaned ones).
- For each one, decide on a retention or cap, extend `history/retention.py`, and test
  it.
- New retention defaults may touch ADR 0030. Propose them to the maintainer first.

**Measure growth**

- Simulate a long run: weeks of status flapping, many incidents, many alerts, many
  sessions. Then measure database size, query times and memory.
- Check:
  - indexes for every hot query (use `EXPLAIN QUERY PLAN`);
  - `VACUUM` / `auto_vacuum`, and that the WAL file does not grow;
  - N+1 queries in list endpoints;
  - memory growth in long-running background tasks, such as the alert engine, the
    push service, the agent hub and the SSE fan-out.
- If the cause is in the product, also fix the SQLAlchemy object growth seen in the
  tests.

**Frontend**

- Bundle size and lazy loading.
- Re-renders in large lists (virtualise if needed).
- Polling intervals; the rule is in `api/live.ts`.
- Leaks in the 3D views: dispose geometries and materials.
- Frame time with `?perf=300`.

**Deliver** numbers measured before and after, and regression tests where it makes
sense, for example a bounded number of queries per endpoint.

### Task 6: Polish the UI, with clarity and contrast

- Go through every view in every theme (`web/src/theme/`, ADR 0007/0018).
- Check text and control contrast against WCAG 2.2 AA:
  - 4.5:1 for text;
  - 3:1 for UI components, focus rings and status colours.

  Add an automated contrast check over the theme tokens, as a vitest test.
- Make status readable without colour alone (icon or text).
- Keep spacing, alignment and type sizes consistent, and keep the visual hierarchy
  clear. Remove clutter.
- Make sure focus is visible everywhere, and respect `prefers-reduced-motion`.
- Take before and after screenshots at desktop and phone widths, and show them to the
  maintainer with `SendUserFile`.
- Keep the existing design language (ADR 0007). A change to the design system itself
  needs approval.

---

## 4. Finish

- `make check` green, `make e2e` green, gitleaks clean, everything pushed to `dev`.
- STATUS and CHANGELOG updated. Remove or update this handover file once its tasks are
  done.
- A final report in German: what was done, what was found, what remains, and what the
  maintainer must decide or test themselves.
- Ask whether `main` may be fast-forwarded. Before that, do a security pass over
  `origin/main..origin/dev`. Push to `main` only after an explicit yes.
