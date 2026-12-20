# Changelog

## Unreleased

## 1.0.0 (2026-12-19)

First version for self-hosters.

- 3D topology and full 2D list of the inventory; incidents, timeline and fault
  simulation on a fictional demo scenario.
- Read-only, evidence-based investigations: rule-based report with cited evidence and
  an optional AI assistant (Anthropic or OpenAI-compatible local models) under the same
  checks; audit log of every check.
- Local accounts with sessions, CSRF protection and sign-in throttling.
- Sources: HTTP/DNS/TLS probes of declared endpoints; Docker hosts through a socket
  proxy with an exact read allowlist.
- One container and a `docker compose` setup.
- Setup assistant and settings in the console (ADR 0015).
- Inventory by hand with HTTP/TCP checks and dependencies across sources; export and
  import of the configuration, also from the command line through stdin and stdout
  (ADR 0016). Imported documents read only plain YAML types: `0x1F`, `1:30` and dates
  stay text.
- Work in the views: "+ Add" (N), context menus in the list and the 3D view, editing
  in the detail panel, delete with Undo (Ctrl/⌘+Z), a command palette (Ctrl/⌘+K) and
  keyboard shortcuts (?); a setup assistant in four steps.
- Modelling by hand (ADR 0017): `runs_on`, `connects_to` and `member_of` next to
  `depends_on`; connect in the views (menu, `C`, palette, drag in 3D) with the fitting
  type preselected; templates for a Docker host with containers, Proxmox with VMs and
  a router with switches and access points; zones as objects (colour, description,
  parent; rename everywhere, delete into another zone); tags; networks with subnet
  and VLAN; the list view as a sortable table with bulk zone, tag and delete and Undo.
- AI provider presets (ADR 0019): Anthropic, OpenAI, OpenRouter, Gemini, Mistral,
  Ollama, LM Studio, vLLM, each saying where the data goes; OpenRouter can be limited
  to providers without data retention (`NEXUS3D_LLM_REQUIRE_ZDR`).
- Several people on one installation (ADR 0020): roles viewer, operator and
  administrator; groups scoped to zones, applied on the server to every answer
  (topology, incidents, the live stream, investigations, audit, settings) and to
  every change; invitations by one-time link; disabling accounts; sessions listed
  and ended by their owner or an administrator; passwords per NIST SP 800-63B.
- Two-factor sign-in (ADR 0021): authenticator apps (TOTP) with recovery codes, and
  passkeys; can be required of administrators; `nexus3d reset-2fa` on the host.
- Secrets at rest encrypted (ADR 0022): the AI key and authenticator secrets, with
  `NEXUS3D_SECRET_KEY` and key rotation.
- Alerts (ADR 0023): rules for incidents (one message per outage), unreadable sources
  and expiring certificates, scoped to zones, resources or tags; e-mail, Discord,
  Slack (and Mattermost) and Telegram; delay against flapping, repeats until
  acknowledged, resolved messages; maintenance windows; a bell with open alerts.
- AI proposals from a description (ADR 0024): "+ Add → Describe (AI)" turns a few
  sentences into zones, resources and relations to review; the server checks every
  step like a click, never changes discovered resources and uses only addresses the
  person wrote; applied as one change with Undo; injection cases in
  `make eval-proposals`.
- Servers in other networks (ADR 0025): a small read-only agent in Go connects out to
  the console over `wss://` (works behind NAT, opens no port), enrols once with a join
  token and its own Ed25519 key, and answers six fixed read operations; Settings →
  Servers adds, revokes and removes servers and shows the agent's snippet.
- Devices around agent hosts (ADR 0027): the agent reads its host's neighbour table
  (no scan, nothing sent to the devices) and the devices appear by themselves, with their subnet;
  "Exclude from discovery" hides one for good, Settings → Servers includes it again or
  turns discovery off per server; `NEXUS3D_DISCOVERY=off` on the host.
- The assistant also creates (ADR 0026 addition): ask it in the chat to add, connect
  or move things and it proposes the changes as a card in the conversation, built
  from your own words and checked like a click; Apply writes them, Undo takes them
  back. It never changes the infrastructure.
- Everyday use: a copy of the database before every upgrade; how long something has
  failed ("down 12 min"); search by tag and address; failures in the browser tab's
  title; sync failures say what to check; reverse proxy and troubleshooting guide.
- Sign-in through a portal such as Authelia or Authentik (forward auth), and single
  sign-on with OpenID Connect (ADR 0033).
- Push notifications to browsers, also with the console closed (ADR 0034).
- Keyboard: `J`/`K` through the resources, `1`–`4` for the views, `F` to fit; fewer
  refreshes while the live stream is connected.
- An opt-in update notice (ADR 0032).
- Console: resolved incidents, a timeline by day with older events, mute one
  resource, CSV export, the 3D view follows the selection, getting started, stop the
  assistant, browser notifications, a phone layout.
- ntfy and Gotify as alert channels (ADR 0023 addendum).
- Telegram: refusals are explained (send the bot /start, add it to the group, a new
  supergroup id, a wrong token); the token is accepted as `bot<token>` or the API
  address. Every channel's failure carries a fixed hint; a test button for web push.
  Names of channels, rules and hosts are lowercased as typed ("Test" was refused, as
  the form's own check was ignored by browsers).
- A failed check is tried again and must fail twice in a row before a target is down;
  until then it is "unconfirmed" without incident or alert; the details list the last
  checks.
- What runs on what, shown by itself: in the city a Proxmox node is the district, each
  guest a block with its name and its containers inside, by Compose project; the
  topology puts a guest's containers next to it; the list folds as a tree, node →
  guest → container.
- A Docker host on its Proxmox guest is one resource: Proxmox's identity, Docker's
  signals, version and container count; down when the guest is stopped, degraded when
  Docker cannot be read; one entry in the list, the city, search, incidents and
  alerts; `merged: false` keeps two.
- The image runs without package manager, pip, uv or bash; the containers have memory,
  process and CPU limits; the socket proxies refuse requests with a body,
  `Transfer-Encoding`, a method override or more than one `Host`; the console's pages
  have no inline styles any more (`style-src 'self'`); the API schema states the
  rules for names, tags and zones.
- Servers in another network (ADR 0036): `docker compose --profile tailscale` joins
  your tailnet and passes only the agents' connection over HTTPS, with no port opened
  and nothing on the internet; `deploy/agent-gateway/` is a Caddy gateway for a public
  name that passes only that path from the servers' addresses. Settings → Servers asks
  where the server is and keeps the address servers reach the console at
  (`NEXUS3D_AGENT_URL` fixes it).
- Check targets the rules refuse are refused when they are saved, every time: also a
  new check to an address that an older check already uses (that slipped through);
  a check stored before the rules shows **misconfigured**, is not counted among the
  statuses and raises no incident or alert.
- Websites and HTTP checks: **Healthy when the answer is** 2xx or 3xx (as before), 2xx
  only, or a list of codes and classes (`expect_status: ["2xx", 401]`).
- The topology names every guest on its frame, as the city does.
- A source without resources (one by hand whose objects were all deleted) is left out
  of the list in the header, unless it cannot be read or was never read.
- Signed release images: the console (`ghcr.io/rallehoii/nexus3d`, amd64 and arm64)
  and the agent (`ghcr.io/rallehoii/nexus3d-agent`, amd64, arm64 and armv7), each
  with an SBOM and build provenance; `docker compose up -d` pulls the console instead
  of building it (`docker-compose.build.yml` builds from the checkout). A version tag
  makes the whole release (workflow "Release").
- Issue forms for bug reports and feature requests; security reports go privately.
- `claude-fable-5-2` with Anthropic's refusal fallback, like the other current models.
- The alert bell shows a firing alert at once: open consoles are told when an alert
  opens, fires or ends (before, the bell could wait up to a minute for its next
  poll).
- Dependencies current as of 2026-12-18: the agent is built with Go 1.27 (Go 1.24
  gets no security fixes any more); fixes for `pyasn1` and `opentelemetry-api`
  (denial of service); the web tool chain without known vulnerabilities. New releases
  of dependencies are taken only once they are two weeks old, and Dependabot proposes
  updates weekly.
- The topology view is grouped like the city: a district per zone (a node of its
  own when a zone has several), resources without a zone by their source instead of
  one "cross-zone" heap, and a block per guest with what runs on it, so a node with
  fifty containers is no longer one long row. Block labels in the city move to
  another corner when they would cover each other.
- Checks, alert channels and the AI's address may no longer reach link-local and cloud
  metadata addresses, multicast, Nexus3d itself or its socket proxy; this machine only
  when an administrator allows it, private networks as administrators choose (Settings
  → Security). Names are resolved once and the connection goes to that checked address
  (ADR 0035).
- A check that timed out is tried again at once with a short limit before it is down
  (15 s of such tries per round; past that, one more failed round confirms).
- Before sign-in, the health check tells only its status (version and checks with a
  session or the metrics token); no `Server: uvicorn` header; no API description by
  default (`NEXUS3D_API_DOCS=true` gives administrators a plain reference without
  outside scripts). The page itself is never cached, hashed assets for a year; a part
  that is gone after an update reloads the page once and then says so. Version 1.0.0
  from one source (`backend/pyproject.toml`).
- The agent image starts: its data folder belongs to the user it runs as (it could not
  write its key and restarted for ever, so the console saw nothing). CI builds and
  starts the image once.
- The agent says why it cannot connect (refused, HTTP 404, no WebSocket upgrade,
  certificate, DNS, timeout) instead of "connection lost".
- The agent image is published to `ghcr.io/rallehoii/nexus3d-agent` (amd64, arm64,
  armv7; signed, with SBOM) by a workflow; the join snippet uses it and adds
  `NEXUS3D_AGENT_INSECURE=1` for a console on `http://`. CI runs again on `main` and
  pull requests.
- When Nexus3d's own network fails (most checks and a local source at once, and a
  self-test of gateway and DNS fails), that is one incident "Nexus3d cannot reach its
  targets" with one message; what it could not check is unknown, not down. The
  timeline shows changes of one moment as one row that opens.
- Docker hosts on a Proxmox guest: "Runs on" links a Docker source to its VM or LXC
  (proposed by name, applied on a yes), so a failing node reaches its containers;
  networks have no status instead of "unknown"; sources without a zone get one (their
  name, or the guest's zone); same names show their host; a ready-made proxy for
  Docker hosts on other machines (`deploy/remote-docker-proxy/`).
- A clearer city with many sources: a district per source for resources without a
  zone, networks hidden unless asked for, fewer lines and labels; the header shows the
  sources as one dot (red with a count when one fails) with a scrollable list.
- Proxmox: the connector trusts Proxmox's own CA when it is pasted (it has no keyUsage
  extension, which Python 3.13 refused); a refused certificate shows as *tls* with the
  reason instead of *unreachable*; the form sets the zone of a host's resources.
- Standard alert rules: a new channel gets outages, unreadable sources and expiring
  certificates unless unticked; an empty rule list offers them.
- The header fits every width from 320 px: what does not fit is under "More"; panels
  lie over the list on tablets instead of crushing it.
- Security hardening: request bodies are limited to 4 MiB; private keys in logs are
  redacted in linear time; deeply nested JSON from agents and services is refused
  cleanly; push notifications stop when the sign-in that subscribed ends; more
  security headers. Long zone names no longer widen the list.
- Faster alert history (one query instead of one per alert) and daily pruning;
  keyboard focus is visible in every field and menu.
- Links: the address bar links to what is selected, **Copy link**, and alert messages
  link to their incident (`NEXUS3D_PUBLIC_URL`).
- Proxmox VE (ADR 0031): nodes, VMs and containers with status and load through the API
  with a read-only token, stored encrypted (Settings → Proxmox).
- History (ADR 0030): availability over a day, a week and a month, a status strip of
  the day and the CPU over the day in the details; investigations are kept 90 days,
  the audit log 365 days (configurable).
- Flapping (ADR 0029): a failure back within 10 minutes reopens its incident instead
  of opening a new one; resources that keep changing are marked "flapping".
- The assistant knows Nexus3d (ADR 0026 addendum): standing instructions about the
  product, modelling and the console, kept to this installation; administrators add
  their own under Settings → AI. A clearer city: solid districts, dependencies as
  tubes with arrowheads.
- Load (ADR 0018, M7b): servers with an agent report CPU and memory of their running
  containers; the city shows the CPU in use as a column of light on each building,
  the detail panel shows both. The demo has fictional load.
- What if and rehearsals (ADR 0028): **What if this fails?** in every resource menu
  highlights everything that depends on it; **Rehearse this failure** and scenarios
  (Simulate → Edit scenarios…) let your own resources fail, simulated, step by step,
  so incidents, alerts and investigations can be tried without touching anything.
  Simulated data stays marked everywhere; one rehearsal at a time, at most an hour.
- The city, upgraded (ADR 0018): streets and raised blocks, street lamps, a sky, soft
  shadows, glow in the night themes, roof details, buildings that stand taller the more
  depends on them, a lower camera, buildings rising on the first view; effects are
  Auto, Shadows and glow, or Plain (legend), Auto drops to Plain when frames get slow.
- The city (ADR 0018), the default 3D view: districts per zone, buildings by type,
  light by status (dark with a red ring when down, amber and hatched when degraded),
  arcs for dependencies with lights flowing where it matters; selection, menus,
  connecting and filters as in the topology; a legend that says what height is not.
- Themes for the whole console: Neon night (default), Miniature, Holo blueprint,
  Black and white; per account, with an installation default; every theme passes
  WCAG AA contrast and keeps status colours apart with red-green colour blindness.
- The assistant (ADR 0026): a panel on the right (header button or `A`) to ask about
  the infrastructure; it reads only with the investigation checks, only in the
  user's area, under budgets, and answers with resource links and cited evidence.
  Conversations per account. **No AI** switch (Settings → AI, setup assistant,
  `NEXUS3D_AI_ENABLED`) hides every AI element and sends nothing anywhere.
- Escape closes a dialog also after saving dropped the focus out of it.
- AI providers: **Test the connection** (Settings → AI) shows the provider's own
  reason; OpenAI's newer models get `max_completion_tokens`; credits (402), unknown
  models (404) and models without tools or structured output on OpenRouter are told
  apart or handled instead of failing as "bad request".
- Automatic copies of the database (daily, the newest seven kept, checked before they
  are kept); `nexus3d backup` and `nexus3d restore`. How often, how many and the
  folder are set in Settings → Backup, which also shows the database, the copies and
  **Copy now**; `NEXUS3D_BACKUP_*` fix them. Interval and number travel with an
  export, the folder does not.
- Files Nexus3d creates (database, journal, copies, key) are readable by it only,
  also databases made by earlier versions.
- Nexus3d watches itself: health checks (database, sync), an alert when it stops
  reading its sources, and optional Prometheus metrics with a token.
- Retention also covers what grew without end (ADR 0030 addendum): resources removed
  from their source more than 30 days ago go with their history; an alert that keeps
  firing keeps its first message and the newest 50 repeats per channel; invitations
  used or expired more than 30 days ago are deleted.
- Form fields (inputs, selects, text areas) show their edge at 3:1 or more in every
  theme (WCAG 1.4.11), with an accent ring when focused.

### Known issues

- Throttling (sign-in, second factor, invitations) and the investigation queue live
  in memory, per process: they start afresh after a restart.
- Relations across sources are declared by hand; connectors do not discover them.
- Redaction of evidence is pattern-based; connectors drop secret fields at the source.
- Labels in very dense rows of the 3D views can still overlap.
