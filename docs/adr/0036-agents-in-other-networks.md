# 0036: Agents on servers in other networks

Status: accepted (2026-11-05). Asked for by the maintainer: the console runs in a
homelab, an agent on a VPS must reach it, "möglichst einfach für den Anwender", without
opening risks. The maintainer chose Tailscale as the default after the options below.

## Context

An agent (ADR 0025) connects out to the console's WebSocket
`/api/v1/agents/connect`; the console never connects to the agent. In one network the
console's LAN address works. From another network (a VPS, a second site) the agent
needs an address it can reach, with TLS it can verify, and the console must not become
reachable for everyone on the way: its sign-in page and API are not meant for the
internet.

Options considered:

- **Publishing the console** (port forward, public reverse proxy): simple, but the
  whole console faces the internet. Refused as the default.
- **A VPN the user runs** (WireGuard by hand): safe, but every user configures keys,
  routes and DNS.
- **Tailscale**: both machines join the user's tailnet; a sidecar next to the console
  gets a `*.ts.net` name with a real certificate and passes on exactly the agents'
  path. No port is opened on the router, nothing reaches the internet (Funnel off).
- **A gateway of one's own** (Caddy): for users without Tailscale; one public name, the
  agents' path only, from the servers' addresses only.

## Decision

- **Tailscale profile** in `docker-compose.yml` (`--profile tailscale`, `TS_AUTHKEY`):
  `tailscale/tailscale` pinned, userspace networking (no capability, no
  `/dev/net/tun`), read-only, no capabilities, `no-new-privileges`, memory, process and
  CPU limits. `deploy/tailscale/serve.json` serves HTTPS on the node's name and
  proxies only `/api/v1/agents/connect` to `nexus3d:8000`; `AllowFunnel` is false. The
  console is not reachable through it. The node's state lives in a volume; the auth key
  is used once.
- **Gateway template** `deploy/agent-gateway/` (Caddy, pinned): automatic certificate
  for a public name, `GET /api/v1/agents/connect` from `AGENT_IPS` only, everything else
  dropped without an answer (`abort`), no admin API, no `Server` header; host network
  to see the agents' own addresses; read-only, all capabilities dropped but
  `NET_BIND_SERVICE`.
- **"Address servers reach the console at"** (`GET/PUT /api/v1/agents/address`,
  administrators; `NEXUS3D_AGENT_URL` fixes it): an http(s) address without
  credentials, path, query or fragment. The agent's command uses it for a server "in
  another network"; "in this network" keeps the address the page is open at. Changes
  are audited. Not exported: it belongs to the installation, not the configuration.
- **Servers dialog**: "In this network" / "In another network"; the latter shows the
  steps (start the profile, read the name with `tailscale serve status`, save it,
  install Tailscale on the server) and the command only once an address is saved. A
  `https://` address needs no `NEXUS3D_AGENT_INSECURE`.
- The egress rules (ADR 0035) refuse the sidecar's name `tailscale` like the socket
  proxy's, so a check cannot be pointed at it.

## Consequences

- The agent's protocol, keys and checks are unchanged: Tailscale or the gateway only
  carry the WebSocket; the agent still signs the console's challenge with its own key,
  and the join token still works once within an hour. A machine on the tailnet that is
  not an agent reaches one path that answers only to agents.
- The tailnet's own access rules (ACLs) can narrow further who reaches the node;
  Nexus3d does not manage them.
- CI job `gateways`: the Caddy template passes the path and drops the rest and
  unlisted addresses (`deploy/agent-gateway/check.sh`); the sidecar starts read-only
  and waits for its login. Signing in to a real tailnet is not tested in CI (it needs
  an account and a key).
- Serving the whole console on the tailnet is possible with another `serve.json`, but
  not set up here: it would need the forwarded headers trusted and is left to the
  operator.
