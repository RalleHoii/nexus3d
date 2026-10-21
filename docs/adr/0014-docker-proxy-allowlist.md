# 0014: Exact allowlist in front of the Docker API

Status: accepted (2026-10-21), refines ADR 0013

## Context

docker-socket-proxy with `CONTAINERS=1, POST=0` filters by method and API section.
`GET` within the container section still reaches container inspect (environment
variables), `archive`/`export` (file contents) and the `attach` websocket (input to
containers with an open stdin, i.e. command execution in such containers). Nexus3d
never makes these requests, but an attacker who takes over the Nexus3d container could.

## Decision

The proxy keeps the image `tecnativa/docker-socket-proxy:v0.5.0` and its entrypoint,
but uses our own haproxy configuration
(`deploy/docker-proxy/haproxy.cfg.template`, mounted read-only over the image's
template). It allows `GET` on exactly these paths of API `v1.41` and refuses
everything else with 403:

| Path | Used for |
|---|---|
| `/v1.41/_ping` | daemon reachable |
| `/v1.41/info` | host name, OS, version |
| `/v1.41/networks` | networks |
| `/v1.41/containers/json` | container list and state |
| `/v1.41/containers/<id>/logs` | logs, by 12 to 64 hex digit id only |

Requests with an `Upgrade` header and `follow=1` are refused. The raw path is matched
(no URL decoding), so encoded separators cannot slip past the patterns. The proxy
container runs with a read-only root filesystem on an internal network without
published ports.

## Consequences

- A new Docker API use in the connector needs a matching line in the allowlist; the
  integration test (`test_docker_integration.py`) checks both lists.
- Pinning `v1.41` in the path also pins the API version the daemon must support
  (Docker 20.10 and later).
- The proxy's environment switches (`CONTAINERS`, `POST`, ...) no longer apply; the
  allowlist is the whole policy.
