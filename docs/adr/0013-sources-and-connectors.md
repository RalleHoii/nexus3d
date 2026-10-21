# 0013: Declared sources, probe and Docker connectors

Status: accepted (2026-10-21)

## Context

v0.1 needs real data from typical self-hosted setups: public endpoints and Docker
hosts. The connectors must stay read-only (ADR 0004) and must not need secrets.

## Decision

- **Configuration file.** `NEXUS3D_CONFIG` names a YAML file of sources (`probe`,
  `docker`). It is validated strictly (unknown keys, credentials in URLs and the
  name `demo` are refused) and holds no secrets. The container reads it from a
  read-only mount.
- **Probe connector.** For each declared URL: the website (HTTP `GET`, redirects not
  followed, body not read, expected codes configurable), its DNS record (resolution)
  and, for HTTPS, its certificate (trust and expiry, degraded below 14 days). The
  website depends on its DNS record and certificate. URLs come only from the file,
  never from tool arguments.
- **Docker connector.** Only through a filtering socket proxy
  (tecnativa/docker-socket-proxy, pinned, `POST=0`, sections `CONTAINERS`,
  `NETWORKS`, `INFO`); a raw socket path is refused by the configuration. The proxy
  filters by method and section only: `GET` within the container section still
  reaches inspect (environment variables), archives (file contents) and the attach
  websocket (input to containers with open stdin). It therefore protects against
  writes through the regular API, not against anyone who can reach it; it must be
  reachable from Nexus3d only. A proxy with an exact path allowlist would close this
  gap (open decision). The
  client has one request method, `GET`, against API `v1.41` (Docker 20.10+). It
  reads the container list, networks, system info and container logs; it never
  calls container inspect, so environment variables are never read. Command lines
  and labels other than the Compose project and service are dropped.
  Container status: running → healthy (unhealthy health check → degraded),
  restarting/paused → degraded, exited/dead → down.
- **Live checks.** Connectors can check a single resource (`get_status_of`), used
  by the diagnosis tool `check_status`.
- **Relations across sources** (e.g. a website served by a container) are not part
  of v0.1. Each source's relations stay within the source, so the shared unique key
  `(from, to, type)` cannot conflict. Linking across sources needs its own
  decision (declared relations in the file, matching rules).

## Consequences

- A Docker host needs a proxy next to it, reachable only from Nexus3d; the
  quickstart and compose file show how.
- Topologies from different sources are separate islands until cross-source
  relations exist.
- CI proves with a real daemon that create, stop, kill and delete through the proxy
  fail and that the connector does not see secrets in container environments; it
  does not prove the proxy is read-only (it is not, see above).
