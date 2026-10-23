# 0025: Nexus3d agent and its protocol

Status: accepted (2026-10-23, proposed 2026-10-22). Direction approved in
`docs/phase-1/01-plan-agent-und-stadt.md` §3 and §6 (agent in Go; it connects out to
the hub; published on ghcr.io). The plan called this ADR "0017"; that number went to
modelling by hand.

## Context

The Docker connector (ADR 0013/0014) needs the hub to reach a socket proxy over the
network: plain HTTP without authentication, and impossible through NAT. Servers in
other networks and home labs behind a router need a small agent per host that
connects **out** to Nexus3d, as Portainer's Edge agent and Beszel do, and that stays
read-only by construction.

## Decision

### Connection

- The agent opens one WebSocket to `wss://<nexus3d>/api/v1/agents/connect`, through the
  same reverse proxy as the console. Requests and answers in both directions travel
  over it with ids. The agent opens no port.
- `ws://` only with `NEXUS3D_AGENT_INSECURE=1`, and then only to loopback or a private
  address. Optionally the server certificate is pinned (SHA-256 of the leaf's public
  key, given in the join snippet).
- Messages are JSON with a protocol version (`v: 1`, negotiated in the hello), at most
  4 MiB, validated against a fixed schema on both sides; malformed messages are
  dropped and counted.

### Identity

1. **Add server** in the console (administrators) creates a server with a name and a
   **one-time join token**: 256 bits, valid for one hour, stored as a hash, shown once,
   inside a ready `docker run`/Compose snippet.
2. On its first start the agent creates an **Ed25519 key pair**; the private key stays
   in its volume. It sends the join token and its public key once; the token is spent.
3. **Every connection:** the hub sends a 32-byte random challenge; the agent signs
   `"nexus3d-agent-v1\n" + server id + "\n" + challenge`. No reusable secret crosses the
   wire and a recorded answer cannot be replayed.
4. **Revoke** disconnects at once and refuses the key from then on. **Rotate key**
   issues a new join token for the same server; the old key works until the new one is
   registered. Every action is audited.
5. An agent only ever feeds **its own source** (`agent` kind, one per server): it
   cannot report resources of another server, whatever it sends.

### Read-only, enforced in the agent

The hub sends an **operation name** from a fixed list with bounded, typed parameters,
never a path, URL or command. The agent refuses anything else, so even a hub taken over
cannot make it do more:

| Operation | Docker API (GET only, API `v1.41`) |
|---|---|
| `ping` | `/_ping` |
| `host_info` | `/info` |
| `list_containers` | `/containers/json?all=1` |
| `list_networks` | `/networks` |
| `container_logs(id, since, tail ≤ 500)` | `/containers/<id>/logs?stdout=1&stderr=1&timestamps=1&since=<n>&tail=<n>` |
| `container_stats(id)` | `/containers/<id>/stats?stream=false&one-shot=true` |

These are the paths of ADR 0014's allowlist plus one-shot stats (load for the city,
ADR 0018). Ids must match `[0-9a-f]{12,64}`. The agent never calls inspect (environment
variables), `exec`, `attach`, `archive` or `export`, and drops command lines and labels
except Compose project and service before sending. It also subscribes locally to
Docker `events` (container state changes only) and forwards them so the views update
within seconds; the hub then re-reads the list.

On the hub, the agent is a transport for the existing Docker connector: the same
parsing, redaction and limits; tools still take only resource ids (ADR 0004).

### Robustness and limits

- Heartbeat every 15 seconds; without it the host's observations go stale after their
  TTL and the usual incident logic applies.
- Reconnect with exponential back-off and jitter (1 s to 60 s).
- At most 4 requests in flight per agent, 10 s per operation, 20 events per second
  (more are merged), 200 agents per hub.

### The agent itself

- Go, one static binary (`CGO_ENABLED=0`) in a distroless image for amd64, arm64 and
  armv7; the only third-party module is a WebSocket library with a permissive licence
  (`github.com/coder/websocket`, ISC).
- Runs as non-root with the socket's group, read-only filesystem, all capabilities
  dropped, `no-new-privileges`; the socket mounted `:ro` (which protects only the file;
  the operation list is the real limit).
- Images signed (cosign, keyless) with an SBOM. **Publishing the image is an external
  action and is asked for separately**; until then the agent is built locally.

### Console

A **Servers** section (Settings, administrators): each server with its state
(connected, disconnected since …, revoked), agent version, last contact and container
count; **Add server** shows the snippets and waits live for the agent; **Revoke** and
**Rotate key**. Servers are exported by name only, never with keys or tokens.

## Consequences

- A second language in the repository (Go) with its own checks in `make check`.
- Containers of agent hosts appear like those of a Docker host today; relations between
  hosts are still declared by hand (ADR 0016/0017).
- The threat model gains: hub taken over, agent taken over, stolen join token,
  man-in-the-middle, replay, an agent lying about other hosts, overload, log injection.
