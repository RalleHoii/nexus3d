# Quickstart

Nexus3d runs as one container. You need Docker with Compose v2.24 or later.

## 1. Start and set up

```sh
git clone https://github.com/RalleHoii/nexus3d.git && cd nexus3d
docker compose up -d
```

This pulls the signed release image `ghcr.io/rallehoii/nexus3d:1` (amd64 and arm64).
To build it from the checkout instead (for example on another platform, or to change
the code): `docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build`.

Open <http://127.0.0.1:8000> within 15 minutes and create the first account. A setup
assistant in four steps follows: start fresh or import a configuration (with the demo
on or off), what to watch (websites, devices, Docker hosts on one page), the AI
assistant, and a summary that confirms a reverse proxy if one was seen. Each step can
be skipped and changed later (ADR 0015).

## Working in the console

Everything you watch is added, changed and deleted where you see it:

| To… | Use |
|---|---|
| Add a website, device, Docker host or configuration | **+ Add** in the header, or `N` |
| Act on a resource (investigate, edit, add a dependency, duplicate, delete) | Right click it in the list or the 3D view, or its **⋯** |
| Add something in a zone | Right click the zone in the 3D view |
| Edit the selected resource | **Edit** in its details, or `E` |
| Delete the selected resource | **Delete**, or `Del`; then **Undo** or `Ctrl/⌘+Z` |
| Find anything or run any action | `Ctrl/⌘+K` |
| Go through the resources, most urgent first | `J` / `K` |
| Switch between city, topology, list and audit log | `1` `2` `3` `4` |
| See all shortcuts | `?` |
| Share what you look at | The address bar, or **Copy link** in a resource's menu |
| Hold alerts about one resource for an hour | **Mute alerts for an hour** in its menu |
| Look back | **Resolved** above the incidents; **Load older** in the timeline |
| Take the list elsewhere | **Export CSV** above the table |
| Hear about a new incident, also with the console closed | The bell → **Notify me in this browser** (push needs HTTPS; Safari also `NEXUS3D_PUBLIC_URL`) |
| Stop the assistant's answer | **Stop** under the question |

On a phone the console is one column (the list first, the city a tap away) and details
open over the whole screen. A new installation shows administrators a short
**Getting started** list until it is done or hidden.

What the console cannot change (the demo, `nexus.yaml`, what Docker discovers) stays
visible in the menus, greyed out, with the reason. **Settings** holds the sources as
tables (also for many at once, e.g. CSV) and what applies to the whole console: AI,
demo, proxy and backups.

Later than 15 minutes, setup needs the one-time token from the log
(`docker compose logs nexus3d | grep "setup token"`). If Nexus3d is reachable by
others before you open it, preset `NEXUS3D_SETUP_TOKEN` in `.env`: then only the
token works.

The demo shows a fictional self-hoster (two VPS and a home server); **Simulate** in
the header starts controlled failures, **Investigate** explains them.

The port is bound to `127.0.0.1` only. For access from other machines, put a reverse
proxy with TLS in front (and, if it rewrites the `Host` header, set
`NEXUS3D_ALLOWED_ORIGINS` in `.env`).

## Accounts, roles and two-factor sign-in

The first account is an administrator. Others join by invitation: **Settings → Users
→ Invite someone** creates a one-time link (72 hours) with a role and groups; the
invited person chooses a username and a password (ADR 0020).

| Role | Can |
|---|---|
| Viewer | look at the zones of its groups |
| Operator | also add, change and delete in those zones, investigate, simulate faults |
| Administrator | everything: settings, sources, AI, accounts, groups, invitations |

A **group** is a set of zones (a zone includes the zones inside it), or all zones.
Viewers and operators see only what is in their groups' zones, also in incidents,
the timeline, investigations and the audit log; a relation to something outside
reads "outside your area". Without a group they see nothing.

Everyone can turn on a second factor under their name at the top right →
**Two-factor**: an authenticator app (QR code) with ten recovery codes, and passkeys
(a fingerprint, face or security key). **Settings → Security** requires one of
administrators (or `NEXUS3D_REQUIRE_2FA_ADMINS=true`). Lost phone and recovery codes:
another administrator resets it under **Users**, or on the host:

```sh
docker compose exec nexus3d nexus3d reset-2fa <username>
```

Passkeys belong to the host name the console is opened under; set
`NEXUS3D_WEBAUTHN_RP_ID` if it is reached under several names of one domain.

## Alerts

**Settings → Alerts** sends a message when something fails and when it is over
(ADR 0023):

1. **New channel**: e-mail (SMTP), Discord or Slack (an incoming webhook URL),
   Telegram (a bot token from @BotFather and the chat id), ntfy (a topic on ntfy.sh,
   long and random, since anyone who knows it reads it) or Gotify (your server and an
   app token). **Send test** checks it.
   The webhook URL, token or password is stored encrypted and never shown again.
2. **New rule**: when (an incident, a source that cannot be read, a certificate that
   expires), for what (everything, zones, resources or tags), where to send it, how
   long to wait before the first message (against flapping) and whether to repeat it.

One outage across several resources is one incident and one message. The bell in the
header shows open alerts; operators acknowledge them (no more repeats) and mute a
zone during maintenance. Try it with the demo: a rule for the zone `app-vps`, then
**Simulate → Cache outage**.

**Rehearse it on your own inventory** (ADR 0028): right-click a resource → **What if
this fails?** highlights everything that depends on it. **Rehearse this failure** makes
it fail, simulated, for 10 minutes: incidents, alerts (marked "[simulated]") and
investigations behave as in a real outage, the infrastructure is not touched, and a
banner says that a rehearsal runs. Longer chains ("the router fails, half a minute
later the NAS slows down") are scenarios: **Simulate → Edit scenarios…**, then start
one from the same menu. `NEXUS3D_SIMULATION=false` turns all simulation off.

Mattermost or Rocket.Chat on your own network: choose Slack and list the host in
`NEXUS3D_ALERT_WEBHOOK_HOSTS`. The same for your own ntfy or Gotify server.

**Telegram, step by step.** In Telegram, ask @BotFather for `/newbot` and copy the
token (the bare token, `bot<token>` or the whole `https://api.telegram.org/bot…` address
all work). Then decide where the messages go:

- to you: open your bot and send it `/start` (a bot may not write first); your numeric
  id is shown by `https://api.telegram.org/bot<token>/getUpdates` after that message;
- to a group: add the bot to the group; its id starts with `-` (a supergroup's with
  `-100`), and changes when Telegram upgrades the group to a supergroup;
- to a channel: make the bot an administrator that may post, and enter `@channelname`
  or `https://t.me/channelname`.

**Send test** says what Telegram answered, as a fixed hint ("send the bot /start
first", "add the bot to the group", "the token is wrong", ...). Telegram's own words are
never shown or stored.

**Outbound connections.** The console sends only to these, from the server it runs on,
so a firewall or egress filter must allow them (HTTPS on port 443 unless noted):

| What | Where to |
|---|---|
| Telegram | `api.telegram.org` |
| Discord, Slack | `discord.com` (also `discordapp.com`), `hooks.slack.com` |
| ntfy, Gotify, Mattermost | `ntfy.sh`, or your own server as listed in `NEXUS3D_ALERT_WEBHOOK_HOSTS` |
| E-mail | your SMTP server and port |
| Push to browsers | `fcm.googleapis.com` (Chrome, Edge, Android), `updates.push.services.mozilla.com` (Firefox), `web.push.apple.com` (Safari), `*.notify.windows.com` |
| Update notice (if turned on) | `api.github.com` |
| Single sign-on (if set up) | your OIDC provider |
| AI (if set up) | the provider you chose |

Behind an outbound proxy, set `HTTPS_PROXY` (and `NO_PROXY` for your own servers) in
the container's environment; the console uses it. Redirects are never followed: a
webhook URL must be the final address. A test that says *connect* or *timeout* means
the server could not reach the service (DNS, firewall, proxy), not that the token is
wrong.

**Links:** set `NEXUS3D_PUBLIC_URL` to the address people open the console at (e.g.
`https://nexus.example`) and every message ends with a link to its incident. The
console's address bar does the same: it always shows a link to what is selected
(`#/resource/…`, `#/incident/…`), and **Copy link** in a resource's menu copies it.
A link opens only what the person signing in may see.

## 2. Watch your own endpoints

Add them with **+ Add → Website**, in the setup assistant or under
**Settings → Websites**. Operators who
prefer a file use `config/nexus.yaml` (mounted read-only into the container); its
sources are shown in the console but can only be changed in the file:

```yaml
sources:
  - name: websites
    kind: probe
    zone: edge
    endpoints:
      - name: shop.example
        url: https://shop.example/health
      - name: router
        url: http://192.0.2.1/
        expect_status: [200, 401]
      - name: status
        url: https://status.example/
        expect_status: ["2xx"]   # a redirect is not healthy here
```

Without `expect_status` any 2xx or 3xx answer is healthy. In the console the same is
**Healthy when the answer is**: 2xx or 3xx, 2xx only, or a list of codes and classes.

Every endpoint becomes a website, its DNS record and (for HTTPS) its certificate.
Probes only send `GET`, never follow redirects and never read response bodies.

A target is **down** only after two failed rounds in a row, and the second of them is
tried once more after 3 seconds; until then it shows as *degraded, unconfirmed*, without an
incident or alert. Change it per source or endpoint with `confirm_after: 3` (1 is
down at the first failed round). The details list the last checks with their time,
duration and reason.

If most checks fail at once together with a local source, Nexus3d tests its own
network first (gateway, DNS, and `NEXUS3D_SELF_TEST_TARGET=host:port` if set, e.g.
your router's web port). When that fails, it opens one incident "Nexus3d cannot reach
its targets" and sends one message; what it could not check shows as unknown, not
down.

**What checks may reach** (Settings → Security, administrators only): websites, checks
by hand, alert channels with a server of their own and the AI's address go out from
where Nexus3d runs. The internet and private networks (your LAN) are allowed; "This
machine" (127.0.0.1, a local model or mail relay) only when you tick it; you can narrow
private networks to a list (`192.168.1.0/24`). Never allowed: link-local and cloud
metadata addresses (169.254.169.254), multicast, Nexus3d's own port and its socket
proxy. A check that is not allowed is refused when you save it; one stored before the
rule (or whose name now points somewhere refused) shows *misconfigured*, is not
counted among the statuses and raises no alert.
`NEXUS3D_EGRESS_LAN` and `NEXUS3D_EGRESS_LOOPBACK` (`true`/`false`) fix the two choices
(ADR 0035).

## 2b. Devices and services by hand

Routers, switches, a NAS or services without an API: **+ Add → Device or service**,
**Settings → By hand** for many at once, or a `kind: manual` source in `nexus.yaml`.
One address field sets the check: a URL is checked by HTTP, `host:port` by connecting
to the port; without one the status shows as unknown. **+ Add → From a template** adds a
Docker host with containers, a Proxmox host with VMs or a router with switches and access
points in one step.

Connect resources with **Connect…** in the context menu (or `C`), then click the other
one in the list or the 3D view; in 3D you can also drag from one object to another, and
the command palette offers "Connect router to switch". The fitting relation is
preselected: `runs_on` (a container on its host, a VM on its hypervisor), `connects_to`
(plugged into a switch or router), `member_of` (part of a network, with `subnet` and
`vlan`) or `depends_on`. References may point to resources of other sources, e.g.
`websites/site:shop.example`, also to discovered ones (ADR 0017):

```yaml
  - name: homelab
    kind: manual
    zone: homelab
    resources:
      - { name: router, type: device, check: { kind: tcp, host: 192.0.2.1, port: 443 } }
      - { name: switch, type: device, connects_to: [router] }
      - { name: lan, type: network, attributes: { subnet: 192.0.2.0/24, vlan: 10 } }
      - { name: nas, type: host, connects_to: [switch], member_of: [lan], tags: [storage] }
      - { name: photos, type: container, runs_on: nas, depends_on: [demo/postgres] }
```

Zones are objects too: right-click a zone (or **Settings → Zones**) to rename it
everywhere, give it a colour, a description or a parent zone, or delete it. The list
view is a table: sort by any column, select several rows (Shift, Ctrl/⌘+A) and move,
tag or delete them at once, with Undo.

## 2c. Describe it in your words (AI proposal)

With an AI assistant configured (section 4), **+ Add → Describe (AI)** turns a few
sentences into a proposal for the inventory, e.g. "A Proxmox host pve at
https://192.0.2.10:8006 in the basement with two VMs; Docker on vm1 runs files, which
needs our postgres". Before anything is sent the dialog says where it goes: your text
and the names, types and zones of the resources you can see, nothing else.

The proposal is a preview: zones, resources and relations the server would add, and
what it refuses and why. Nothing changes until you press **Apply**; then it is one
change with **Undo** (also Ctrl/⌘+Z). Discovered resources are never changed (relations
can point at them), an address is only used if you wrote it, and operators stay in
their zones. Operators and administrators can ask 30 times a day; a preview is valid
for an hour.

`make eval-proposals` runs the injection cases against your provider (costs money);
`make eval-proposals ARGS=--obedient` runs them with a scripted model that follows
every injected instruction.

## 3. Read a Docker host

```yaml
  - name: homeserver
    kind: docker
    url: http://socket-proxy:2375
    zone: homeserver
```

```sh
docker compose --profile docker up -d
```

This starts [docker-socket-proxy](https://github.com/Tecnativa/docker-socket-proxy)
with our allowlist (`deploy/docker-proxy/haproxy.cfg.template`, ADR 0014): only `GET`
on the five Docker API paths Nexus3d uses (ping, info, networks, container list,
container logs) gets through; container inspect, file archives, attach and every
write are refused. Nexus3d never gets the Docker socket itself (access to it equals
root on the host) and never reads environment variables. A Docker host elsewhere
needs its own proxy with the same allowlist, reachable only from Nexus3d.

**Docker on a Proxmox guest.** If the Docker host is a VM or LXC that the Proxmox
source also reads, choose it under **Runs on** (Settings → Docker). The console proposes
the guest named like the host Docker reports ("Is it mgmt01?") and links it only when
you say yes. Then the guest and its Docker host are **one resource**: Proxmox says what
it is, Docker adds its signals, version and container count; it is down when the guest
is stopped and degraded when the guest runs but Docker cannot be read. A failing node
reaches its containers in incidents and investigations, and the containers stand in
the guest's zone. Untick **One resource with it** to show two linked resources again
(`merged: false`). A Docker host without a zone gets the zone of what it runs on, or
its own name.

### Docker hosts on other machines

For a Docker host the console reaches over the network, use the ready-made folder
`deploy/remote-docker-proxy/` on that host: the same allowlist as above (ADR 0014),
published only on the host's LAN address, and answering only Nexus3d's address.

```sh
# on the Docker host
cp -r deploy/remote-docker-proxy ~/nexus3d-proxy && cd ~/nexus3d-proxy
cp .env.example .env    # LAN_IP: this host's address; NEXUS3D_IP: where Nexus3d runs
docker compose up -d
```

Then in the console: **Settings → Docker → Add Docker host**, address
`http://<LAN_IP>:2375`. Keep the host's firewall closed to everyone else as well; the
proxy's address check is the second lock, not the first. On Proxmox, for example, allow
only port 2375 from the Nexus3d address in the guest's firewall (Datacenter or VM →
Firewall: rule "IN ACCEPT, source <Nexus3d IP>, dest. port 2375", then a rule that
drops 2375 from all others, and enable the firewall for that guest). Plain HTTP stays
inside your LAN; across networks, use the agent (section 3b) instead.

## 3a. Proxmox VE

Nexus3d reads nodes, VMs and LXC containers with their status and load through the
Proxmox API, with a token that can only read. On the Proxmox host:

```sh
pveum user add nexus@pve --comment "Nexus3d (read only)"
pveum acl modify / --users nexus@pve --roles PVEAuditor
pveum user token add nexus@pve read --privsep 0
```

The last command prints the token's secret once. In the console: **Settings → Proxmox**,
the API address (e.g. `https://pve.example:8006`), the token ID `nexus@pve!read` and the
secret. Proxmox uses its own certificate authority by default: paste
`/etc/pve/pve-root-ca.pem` into the certificate field (Nexus3d then trusts exactly that
one, and refuses any other certificate). The secret is stored encrypted, never shown
again and never exported; Nexus3d only sends `GET` to the version and the cluster's
resources. VMs and containers appear running on their node, templates are left out.
They stand in the zone chosen in the form (a new host proposes its own name; empty:
grouped by the source in the views, and listed as "cross-zone").

If the source says *tls*, the certificate was refused, with the reason next to it:
paste `/etc/pve/pve-root-ca.pem`, and use the address or name the node's certificate
was made for (by default the node's name and IP address).

## 3b. Servers in other networks (agent)

For a server the console cannot reach directly (another network, a home lab behind a
router), run the small Nexus3d agent there. It connects **out** to the console over
`wss://`, opens no port and can only read: a fixed list of operations on the Docker
API, never commands or changes (ADR 0025).

1. **Settings → Servers → Add server**: a name (e.g. `pve-01`) and optionally a zone.
2. The console shows a `docker run` or Compose snippet with a one-time join token
   (valid for an hour). Run it on the server: it pulls
   `ghcr.io/rallehoii/nexus3d-agent:1` (amd64, arm64, armv7; signed with cosign,
   with an SBOM). For a console on plain `http://` the snippet adds
   `NEXUS3D_AGENT_INSECURE=1`. To build it yourself: `docker build -t nexus3d-agent agent/`.
3. The console waits and shows "Connected: N containers found". From then on the agent
   signs in with its own key; containers appear like those of a Docker host, and state
   changes within seconds.

**Revoke** disconnects a server at once and refuses its key; **New join token** lets
it join again with a new key (start the agent with a fresh volume). The console must be
reachable over HTTPS; on a private network `NEXUS3D_AGENT_INSECURE=1` allows plain
HTTP to private addresses. See `agent/README.md` for the variables.

### Servers in another network

When the server cannot reach the console's LAN address (a VPS, a second site), choose
**In another network** in the dialog (ADR 0036). The simplest way is Tailscale; no port
is opened on your router and nothing reaches the internet:

1. In the Tailscale admin console, turn on HTTPS certificates and create an auth key.
2. On the machine Nexus3d runs on:

   ```sh
   TS_AUTHKEY=tskey-auth-... docker compose --profile tailscale up -d
   docker compose exec tailscale tailscale serve status
   ```

   The second line shows the address, `https://nexus3d.<your-tailnet>.ts.net`. Only the
   agents' connection is passed on to Nexus3d; the console itself stays where it is.
3. Enter that address under **Address servers reach the console at** and save it (or
   set `NEXUS3D_AGENT_URL`).
4. On the server, install Tailscale and sign in to the same tailnet
   (`curl -fsSL https://tailscale.com/install.sh | sh && sudo tailscale up`), then run
   the command the dialog shows. Keep "Find the devices" ticked (the host's network),
   so the agent resolves the `ts.net` name like the server does.

Without Tailscale, `deploy/agent-gateway/` is a Caddy gateway for a public name: it gets
a certificate by itself and passes only `GET /api/v1/agents/connect`, from the
addresses in `AGENT_IPS` only; everything else is dropped without an answer. Copy the
folder to the console's machine, fill in `.env` from `.env.example`, open ports 80 and
443 to it, `docker compose up -d`, and enter `https://<GATEWAY_NAME>` as the address.

**Devices on the network** (ADR 0027): with "Find the devices on this server's network"
ticked, the snippet runs the agent with `--network host`, and the devices the server
talks to (router, NAS, printers, other servers) appear by themselves, named by reverse
DNS where it knows them. Nothing is scanned: the agent reads which neighbours the
server's kernel already knows. Found devices have no status of their own; declare one
by hand with a check to watch it. Right click → **Exclude from discovery** hides one for
good; Settings → Servers lists the excluded ones ("Include again") and turns discovery
off per server. If it says the agent "sees only its container network", start it with
`--network host`.

## Views and themes

**City** (the default 3D view), **Topology**, **List** and **Audit** are in the header;
the choice is kept in this browser. In the city, a zone is a district and a resource a
building: its shape tells the type (the legend lists them), its light the status, and
it stands taller the more depends on it. On servers with an agent (and in the demo) a
column of light on the front shows the CPU in use; the detail panel lists CPU and
memory. The details also show **History**: availability over 24 hours, 7 and 30 days,
the statuses of the day and the CPU over the day. Investigations are kept 90 days and
the audit log 365 days (`NEXUS3D_RETENTION_INVESTIGATIONS_DAYS`,
`NEXUS3D_RETENTION_AUDIT_DAYS`; 0 keeps for ever). The legend also chooses the **effects**: Auto
(shadows and glow, dropped when frames get slow), Shadows and glow, or Plain for weak
graphics. Without WebGL the console opens the list. Resources without a zone stand in
a district per source; Docker's networks are hidden in the city unless **Show
networks** is ticked in the legend. Labels name hosts and what fails from afar, the
rest nearby; hovering names any building.

The dot in the header is the sources: green while all are read, red with a count when
one is not; a click lists them with the reason.

Each account chooses its theme in its account dialog (**Appearance**): Neon night,
Miniature, Holo blueprint or Black and white (status without colour, also for printing).
An administrator sets the installation's theme under **Settings → Appearance**.

## 4. Demo and AI assistant

Both are in the setup assistant and under **Settings**. What is sent to an AI
provider is shown before each investigation (ADR 0012); its API key is stored on the
server and never shown again.

**Does it work?** Under **Settings → AI**, **Test the connection** sends one short
request with the saved settings (nothing about your infrastructure) and shows what
the provider answered, in its own words. Common answers:

- *the provider refused the API key* (HTTP 401): the key is wrong or for another
  provider; enter it again and save.
- *the provider wants credits or payment* (HTTP 402): on OpenRouter, add credits; it
  also refuses when the credits do not cover the reserved answer length
  (`NEXUS3D_LLM_MAX_OUTPUT_TOKENS`, default 16000). Free models end in `:free`.
- *the provider does not know this model* (HTTP 404): check the exact model name
  (OpenAI: e.g. from platform.openai.com; OpenRouter: `provider/model` from
  openrouter.ai/models). With "zero data retention" on, OpenRouter also answers 404
  when no endpoint of the model qualifies.

Models that take no tools still answer (from what they are given, without reading
more); OpenAI's newer models get the answer length as `max_completion_tokens`, other
servers as `max_tokens`, and the console switches once if a server wants the other.

**No AI at all:** choose "No AI" in the setup assistant or under **Settings → AI**.
The console then shows no assistant, no AI option in investigations and no proposals,
and sends nothing to any provider; the provider settings stay stored for later.
`NEXUS3D_AI_ENABLED=false` fixes it for the operator.

**The assistant** (with a provider set up): the **Assistant** button in the header,
or `A`, opens a panel on the right; it stays open per browser. Ask about your
infrastructure ("what is down and why?", "what depends on postgres?"). The assistant
only reads, with the investigation checks (status, dependencies, changes, logs), only
in your area; answers name resources as links and cite the evidence they rely on.
Operators and administrators can ask, at most 200 questions a day each; each
account keeps its newest 20 conversations, which nobody else can read (ADR 0026).

It also **creates**: "add a NAS called nas-01 in the basement at http://192.0.2.50/,
Nextcloud depends on it" gets a proposal card in the conversation, built from your own
words and checked like a click, with what is accepted and what is refused. **Apply**
writes it to the inventory, **Undo** takes it back; until then nothing changes. It
never changes the infrastructure itself, and an address is used only if you typed it.

The assistant knows what Nexus3d is and how the inventory is modelled. Tell it what is
particular to your installation under **Settings → AI → Instructions for the
assistant**, e.g. "Host names follow site-role-number" or "The shop matters most"; the
chat and proposals follow them within their rules.

The same settings can also be fixed through `.env` (see `.env.example`), e.g.
`NEXUS3D_DEMO=false` or `NEXUS3D_LLM_PROVIDER=anthropic` with `NEXUS3D_LLM_API_KEY`.
The console then shows them as set by the server. Data lives in the `nexus3d-data`
volume.

## Watching Nexus3d itself

- `/api/v1/health` is open and answers only `{"status": "ok"}` (or `degraded`,
  `failed`). Signed in, or with the metrics token as bearer token, it also reports the
  version and two checks: the database reads, and the sources were read within the last
  rounds (at least 5 minutes). It answers 503 when the database cannot be read; the
  container's health check uses it.
- The API's description is off. `NEXUS3D_API_DOCS=true` shows administrators a plain
  reference at `/api/docs` and the OpenAPI document at `/api/v1/openapi.json`.
- An alert rule for **unreadable sources** also fires when Nexus3d has stopped reading
  its sources altogether.
- With `NEXUS3D_METRICS_TOKEN` set, Prometheus can scrape `/api/v1/metrics` with that
  token (`authorization: { credentials: <token> }`): sources up and their last read,
  resources by status, open incidents, firing alerts, failed alert messages,
  connected agents, a stalled sync.

## Other Docker platforms

The image needs nothing but the `Dockerfile` in the repository root, so any platform
that builds a Dockerfile from Git (a PaaS, Portainer, plain Docker) runs it:

| Setting | Value |
|---|---|
| Build | `Dockerfile` in the repository root |
| Port | `8000`, plain HTTP; let the platform's proxy terminate TLS |
| Volume | `/data`: accounts, settings, inventory, audit log. Without it, a redeploy loses them |
| Secret key (recommended) | `NEXUS3D_SECRET_KEY`: base64 of 32 random bytes (`openssl rand -base64 32`), kept outside the volume. Without it, Nexus3d creates `/data/secret.key` |

Nothing else is required: open the address and the setup assistant takes over,
including the question whether a reverse proxy is in front. Optional, for operators
who want to fix settings outside the console: `NEXUS3D_SETUP_TOKEN`,
`NEXUS3D_SECRET_KEY`, `NEXUS3D_REQUIRE_2FA_ADMINS`, `NEXUS3D_FORWARDED_ALLOW_IPS`, `NEXUS3D_CONFIG` (a mounted `nexus.yaml`),
`NEXUS3D_DEMO`, `NEXUS3D_LLM_*` (see `.env.example`).

With plain Docker:

```sh
docker build -t nexus3d .
docker run -d --name nexus3d -p 127.0.0.1:8000:8000 -v nexus3d-data:/data \
  --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges:true \
  nexus3d
```

Reading a Docker host needs the socket proxy of section 3 beside it, with the same
allowlist, on a network only Nexus3d shares.

## Behind a reverse proxy

Nexus3d speaks plain HTTP on port 8000; let a reverse proxy add TLS. Three things must
pass through it: the live updates (`/api/v1/events/stream`, Server-Sent Events, must
not be buffered), the agents' connection (`/api/v1/agents/connect`, a WebSocket) and
the original host and scheme (`Host`, `X-Forwarded-Proto`, `X-Forwarded-For`).

Caddy does all of it by itself:

```
nexus.example {
    reverse_proxy 127.0.0.1:8000
}
```

nginx needs the WebSocket upgrade and long reads spelled out:

```nginx
server {
    listen 443 ssl;
    server_name nexus.example;
    # ssl_certificate ...; ssl_certificate_key ...;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $connection_upgrade;
        proxy_buffering off;        # live updates arrive at once
        proxy_read_timeout 1h;      # the stream and the agents stay connected
    }
}

# in the http block:
map $http_upgrade $connection_upgrade { default upgrade; "" close; }
```

Traefik and most platform proxies (Coolify, Portainer, a PaaS) need nothing extra.

Then tell Nexus3d about the proxy: answer yes in the setup assistant (or **Settings →
Proxy**; this trusts proxies in private networks), or set
`NEXUS3D_FORWARDED_ALLOW_IPS` to the proxy's exact address. Without it, sign-in
throttling sees every person as the proxy, and one person's wrong passwords slow down
everyone. With HTTPS in front, also set `NEXUS3D_COOKIE_SECURE=true`. If the proxy
rewrites the `Host` header, add the public address to `NEXUS3D_ALLOWED_ORIGINS`
(e.g. `["https://nexus.example"]`), or every change is refused.

## Updating, backups

`git pull && docker compose pull && docker compose up -d` (built from the checkout:
`git pull`, then the build command from section 1); migrations run at start. The image
tag `1` follows every 1.x release; to stay on one, set `image:` to e.g.
`ghcr.io/rallehoii/nexus3d:1.0.0`. Releases are signed; to check one:
`cosign verify ghcr.io/rallehoii/nexus3d:1 --certificate-identity-regexp '^https://github.com/RalleHoii/nexus3d/' --certificate-oidc-issuer https://token.actions.githubusercontent.com`. To hear about new
versions, switch on **Settings → Security → Updates** (once a day it asks GitHub for
the latest release; nothing about your installation is sent). Before they change
the database, Nexus3d copies it to `nexus3d-before-upgrade-<schema>-<time>.db` in the
backup folder; these copies are never removed automatically (delete them yourself once
the new version runs well). To go back, start the older version and restore that copy
(below). A database from a newer version is refused with a message instead of being
changed.

- **Configuration:** **Settings → Backup** downloads it as YAML (no secrets) and
  imports it with a preview, merging or replacing; the setup assistant can start from
  such a file. From the command line, through stdin and stdout (the container's file
  system is read-only):

  ```sh
  docker compose exec nexus3d nexus3d export > nexus3d-config.yaml
  docker compose exec -T nexus3d nexus3d import - --dry-run < nexus3d-config.yaml
  docker compose exec -T nexus3d nexus3d import - < nexus3d-config.yaml
  ```

  Add `--replace` to remove sources the file does not mention. A running server
  applies a command-line import at its next start or settings change.
- **Automatic copies:** the console copies its database, consistent while it runs
  and checked before it is kept. **Settings → Backup → Copies of the database** shows
  the database and sets how often (every 6, 12, 24 or 48 hours, weekly, or off), how
  many stay (default: once a day, the newest seven) and the folder (default:
  `backups/` next to the database in the volume). To keep them on another disk or a
  NAS, mount it into the container and choose that folder; it must be writable by
  Nexus3d, and on a real disk (a folder in `/tmp` is lost at a restart). An existing
  folder keeps its permissions; the copies in it are readable by Nexus3d only. **Copy now** makes one at once, as does `nexus3d backup` (same folder and number
  kept). Copies are not
  downloadable in the browser: each holds every account's password hash. An operator
  can fix all of it with `NEXUS3D_BACKUP_INTERVAL_HOURS`, `NEXUS3D_BACKUP_KEEP` and
  `NEXUS3D_BACKUP_DIR`; the console then only shows it. To put one back, stop the console first (restore
  refuses while it runs, and takes only a Nexus3d copy this version can read); the
  database before is kept next to it:

  ```sh
  docker compose stop nexus3d
  docker compose run --rm nexus3d nexus3d restore /data/backups/nexus3d-20260115T120000Z.db
  docker compose start nexus3d
  ```

  With the default folder the copies are in the same volume: choose a mounted folder,
  or copy them elsewhere now and then.
- **Everything** (accounts, settings, inventory, audit log): stop the container and
  copy the `nexus3d-data` volume (one SQLite database). The AI key and the
  authenticator secrets in it are encrypted (ADR 0022): keep the secret key too
  (`NEXUS3D_SECRET_KEY`, or `secret.key` in the volume). Without it the AI key must
  be entered again and two-factor accounts need `nexus3d reset-2fa`. To change the
  key, start once with the new one in `NEXUS3D_SECRET_KEY` and the old one in
  `NEXUS3D_SECRET_KEY_OLD`.

## One sign-in through your portal (forward auth)

If a sign-in portal (Authelia, Authentik, oauth2-proxy, …) already sits in front of
your services, Nexus3d can take its word for who someone is (ADR 0033):

1. Create the accounts in Nexus3d as usual (invite, role, groups), with the same user
   names the portal sends. Nothing is created from the portal.
2. In `.env`:

   ```sh
   NEXUS3D_FORWARD_AUTH_HEADER=Remote-User          # the header with the user name
   NEXUS3D_FORWARD_AUTH_SECRET=<openssl rand -hex 32>
   ```

3. Let the proxy send the secret with every request to Nexus3d, e.g. Caddy:

   ```
   nexus.example {
       forward_auth authelia:9091 {
           uri /api/authz/forward-auth
           copy_headers Remote-User
       }
       reverse_proxy 127.0.0.1:8000 {
           header_up X-Nexus3d-Proxy-Secret <the secret>
       }
   }
   ```

   nginx: `proxy_set_header X-Nexus3d-Proxy-Secret <the secret>;` next to the headers
   from the reverse proxy section.

The proxy must set the user header itself and drop one the browser sent (check your
proxy's documentation for its forward-auth integration); Nexus3d refuses a request
with the header twice, so a proxy that only appends cannot be fooled into the
browser's value.

Opening the console then signs in the portal's user, without Nexus3d's password and
second factor (the portal's count instead). A request with the user header but without
the secret is ignored, so keep the secret in the proxy only. Signing out of Nexus3d
ends its session; signing out of the portal ends it at the next request.

## Single sign-on (OIDC)

Nexus3d can sign people in with an OpenID Connect provider (Authentik, Keycloak,
Authelia, Zitadel, Google, …; ADR 0033):

1. At the provider, create a confidential client (authorization code flow) with the
   redirect address `https://nexus.example/api/v1/auth/oidc/callback`.
2. In `.env`:

   ```sh
   NEXUS3D_PUBLIC_URL=https://nexus.example
   NEXUS3D_OIDC_ISSUER=https://auth.example/application/o/nexus3d/
   NEXUS3D_OIDC_CLIENT_ID=nexus3d
   NEXUS3D_OIDC_CLIENT_SECRET=<from the provider>
   NEXUS3D_OIDC_NAME=Authentik                 # the button: "Sign in with Authentik"
   ```

3. Each person signs in once with the password and links their account under
   **Account → Password → Link Authentik**. From then on **Sign in with Authentik**
   signs in exactly that account. Names at the provider are never matched, so
   renaming oneself there changes nothing.

Passwords keep working beside it. An account with a Nexus3d second factor still enters
it after the provider.

## Troubleshooting

The console shows short reasons; the details (with addresses and answers, which the
console never shows) are in the log: `docker compose logs nexus3d`.

| You see | Check |
|---|---|
| A source: *sync failed: unreachable* | The address and port, that the service runs, and that the Nexus3d container can reach it (a container's `localhost` is not the host's) |
| *timeout* | The same, and whether a firewall drops instead of refusing |
| *tls* | The certificate was refused (the reason is shown): paste the server's CA (Proxmox: `/etc/pve/pve-root-ca.pem`) and use the name or address its certificate is for |
| *auth* | The token or credentials and their rights (Proxmox: a token with `PVEAuditor`, privilege separation as in section 3a) |
| *invalid data* | It answered, but not like the API: the address points at a login page, a proxy or the web interface instead of the API |
| *unsupported* | The version or kind; please report it with the version |
| Every change fails with "Cross-origin request refused" | Behind a proxy that rewrites `Host`: `NEXUS3D_ALLOWED_ORIGINS` (above) |
| The view does not update by itself | The proxy buffers the live stream (`proxy_buffering off`, above) |
| An agent never connects | `docker logs nexus3d-agent`: the `hub=` of the first line is where it connects (`localhost` there is the server itself), each `disconnected` line says why: *connection refused* (nothing listens there, e.g. the console's port is bound to `127.0.0.1`), *HTTP 404* or *does not pass the WebSocket upgrade* (a reverse proxy, above), *not trusted* (`wss://` needs a valid certificate or `NEXUS3D_PIN`), *rejected* (the join token is spent or older than an hour: **New join token**); a `stopped` line with *not writable*: an image from before 2026-11-05 left a volume owned by root, remove it (`docker rm -f nexus3d-agent && docker volume rm nexus3d-agent`) and run the command again with a new join token |
| Everyone is slowed down at sign-in | The proxy is not trusted: **Settings → Proxy** or `NEXUS3D_FORWARDED_ALLOW_IPS` |
| It does not start: "from a newer Nexus3d" | The database was upgraded by a newer version: start that one, or restore a copy made before the upgrade |
| It does not start: "No copy of the database could be made" | The backup folder is full or not writable: free space or set `NEXUS3D_BACKUP_DIR`. The database was not changed |
| A channel's test: *connect* or *timeout* | The server's outbound access to the service (section "Alerts", outbound connections): DNS, firewall, proxy |
| A channel's test: *telegram_…* | The hint next to it; usually the bot was never sent `/start`, or is not in the group |
| Locked out with a lost phone | `nexus3d reset-2fa <name>` on the host (section "Accounts") |
