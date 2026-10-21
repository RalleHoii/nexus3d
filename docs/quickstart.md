# Quickstart

Nexus3d runs as one container. You need Docker with Compose v2.24 or later.

## 1. Start the demo

```sh
git clone <your fork or the release> nexus3d && cd nexus3d
docker compose up -d --build
docker compose logs nexus3d | grep "setup token"
```

Open <http://127.0.0.1:8000>, enter the setup token from the log and create the
first account. The demo shows a fictional self-hoster (two VPS and a home server);
**Simulate** in the header starts controlled failures, **Investigate** explains them.

The port is bound to `127.0.0.1` only. For access from other machines, put a reverse
proxy with TLS in front and set `NEXUS3D_COOKIE_SECURE=true` (and, if it rewrites the
`Host` header, `NEXUS3D_ALLOWED_ORIGINS`) in `.env`.

## 2. Watch your own endpoints

Edit `config/nexus.yaml` (mounted read-only into the container):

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
```

Every endpoint becomes a website, its DNS record and (for HTTPS) its certificate.
Probes only send `GET`, never follow redirects and never read response bodies.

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
with `POST=0`: only `GET`/`HEAD` reach the Docker API, and only the container,
network and system-info sections. Nexus3d never gets the Docker socket itself (access
to it equals root on the host). Nexus3d itself only lists containers and networks and
reads container state and logs; it never reads environment variables.

The proxy is a coarse filter, not a read-only guarantee: within the container
section, `GET` also reaches container inspect (including environment variables),
file archives and the attach websocket (input to containers with an open stdin).
Keep it reachable from Nexus3d only, as the compose file does with an internal
network. A Docker host elsewhere needs its own proxy, reachable only from Nexus3d.

## 4. Turn off the demo, configure the AI assistant

In `.env` next to `docker-compose.yml` (see `.env.example`):

```sh
NEXUS3D_DEMO=false
# optional, see ADR 0012: what is sent where is shown before each investigation
NEXUS3D_LLM_PROVIDER=anthropic
NEXUS3D_LLM_API_KEY=...
```

Then `docker compose up -d` again. Data lives in the `nexus3d-data` volume.

## Updating, backups

`git pull && docker compose up -d --build`; migrations run at start. To back up,
stop the container and copy the `nexus3d-data` volume (one SQLite database).
