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

The query string is allowlisted too: none for ping, info and networks, `all=1` for
the list, and for logs exactly the connector's
`stdout=1&stderr=1&timestamps=1&since=<n>&tail=<n>`. A denylist of values would not
hold: Docker decodes the query and reads any value but `0`/`false`/`no`/`none` as
true, so `follow=yes` or `fol%6Cow=1` would open an endless log stream. Requests with
an `Upgrade` header are refused. Path and query are matched raw (no URL decoding), so
encoded characters cannot slip past the patterns. The proxy container runs with a
read-only root filesystem, no capabilities and `no-new-privileges`, on an internal
network without published ports.

## Consequences

- A new Docker API use in the connector, or a change to its query parameters, needs a
  matching line in the allowlist; the
  integration test (`test_docker_integration.py`) checks both lists.
- Pinning `v1.41` in the path also pins the API version the daemon must support
  (Docker 20.10 and later).
- The proxy's environment switches (`CONTAINERS`, `POST`, ...) no longer apply; the
  allowlist is the whole policy.

## Addendum (2026-11-05, finding 7 of the test against a real installation)

Besides the allowlist of paths and queries, the proxy refuses with 400 what a read
never carries: a `Transfer-Encoding` header (together with `Content-Length` the
classic request smuggling, which passed with 200), a body (`Content-Length` above 0;
lengths that differ HAProxy refuses by itself, two equal ones it reads as one, as
RFC 9110 allows), the method override headers
(`X-HTTP-Method-Override`, `X-Method-Override`, `X-HTTP-Method`) that an API behind
could honour, and any number of `Host` headers but one. The same rules in
`deploy/docker-proxy/` and `deploy/remote-docker-proxy/`; both containers are bounded
(64 MiB, 64 processes, half a CPU). `test_docker_integration.py` sends these requests
raw, as no HTTP client would send them.
