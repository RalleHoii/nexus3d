# Nexus3d agent

A small, read-only agent that connects one Docker host to a Nexus3d console
(ADR 0025, `docs/adr/0025-agent-and-protocol.md`). It connects **out** to the console
over `wss://`, so it works behind NAT and opens no port.

- It knows six read operations and nothing else: `ping`, `host_info`,
  `list_containers`, `list_networks`, `container_logs` (at most 500 lines) and
  `container_stats` (one shot). Each becomes exactly one `GET` on the Docker API
  (`internal/ops`); the console cannot send paths, URLs or commands.
- It never calls container inspect (environment variables), `exec`, `attach`,
  `archive` or `export`.
- One more operation, `neighbours`, never reaches Docker (ADR 0027): the agent reads
  which devices its host's kernel knows as neighbours (one netlink dump, IPv4 and
  IPv6) and the host's interfaces, and the console shows them. It sends nothing to the
  devices and needs no capability; it takes no parameters. Names come from reverse DNS
  through the host's resolver. It needs the host's
  network (`--network host`) to see more than Docker's bridge. `NEXUS3D_DISCOVERY=off`
  turns it off.
- On the first start it creates an Ed25519 key pair in `/data`; the private key never
  leaves the host. Every connection signs a fresh challenge.

## Run

In the console: **Settings → Servers → Add server**. It shows a command like this,
with a one-time join token valid for an hour:

```sh
docker run -d --name nexus3d-agent --restart unless-stopped \
  --network host \
  --read-only --cap-drop ALL --security-opt no-new-privileges \
  --group-add "$(stat -c %g /var/run/docker.sock)" \
  -v /var/run/docker.sock:/var/run/docker.sock:ro \
  -v nexus3d-agent:/data \
  -e NEXUS3D_URL=https://nexus3d.example.org \
  -e NEXUS3D_JOIN_TOKEN=<token> \
  ghcr.io/rallehoii/nexus3d-agent:1
```

The token is needed once; afterwards the agent signs in with its key.

| Variable | Meaning |
|---|---|
| `NEXUS3D_URL` | The console's address, `https://…` |
| `NEXUS3D_JOIN_TOKEN` | One-time token from the console (first start only) |
| `NEXUS3D_PIN` | Optional: SHA-256 of the console certificate's public key, for a certificate of your own |
| `NEXUS3D_AGENT_INSECURE=1` | Allow `http://`, only to loopback or private addresses |
| `DOCKER_SOCKET` | Default `/var/run/docker.sock` |
| `NEXUS3D_DISCOVERY=off` | Do not offer the devices around the host (ADR 0027) |
| `NEXUS3D_DISCOVERY_NAMES=off` | Find devices, but ask no reverse-DNS questions |

## When it does not connect

`docker logs nexus3d-agent`. The first line shows `hub=`: the address it connects to,
from the server's point of view (`localhost` is the server itself). Each `disconnected`
line gives the reason: *connection refused* (nothing listens there; a console published
on `127.0.0.1` takes no connections from other hosts), *HTTP 404* or *does not pass the
WebSocket upgrade* (a reverse proxy must pass `/api/v1/agents/connect`), *not trusted*
(certificate), *rejected* (join token spent or older than an hour), *no answer in time*
(firewall). A line `stopped` means it gave up: the message says what to set; *not
writable* means a volume made by an image before 2026-11-05, which belongs to root:
`docker rm -f nexus3d-agent && docker volume rm nexus3d-agent`, then the command with a
new join token.

## Develop

```sh
make check-agent      # gofmt, go vet, go test -race
docker build -t nexus3d-agent agent/
```

## Image

`.github/workflows/images.yml` publishes `ghcr.io/rallehoii/nexus3d-agent` for
amd64, arm64 and armv7 (cross-compiled, no emulation), with an SBOM and build
provenance, signed keyless with cosign. A release (`v*` tag, workflow "Release") tags
the version (`1.0.0`), `1.0`, `1` and `latest`; started by hand from a branch, the
branch name and `sha-<commit>`. The console's command uses `1`, so a 2.x release is
never pulled by itself. Check a pull with

```sh
cosign verify ghcr.io/rallehoii/nexus3d-agent:1 \
  --certificate-identity-regexp '^https://github.com/RalleHoii/nexus3d/' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

A new package on ghcr.io is private: make it public once in the package's settings,
or hosts must log in to pull it.
