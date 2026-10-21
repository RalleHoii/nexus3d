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
with our allowlist (`deploy/docker-proxy/haproxy.cfg.template`, ADR 0014): only `GET`
on the five Docker API paths Nexus3d uses (ping, info, networks, container list,
container logs) gets through; container inspect, file archives, attach and every
write are refused. Nexus3d never gets the Docker socket itself (access to it equals
root on the host) and never reads environment variables. A Docker host elsewhere
needs its own proxy with the same allowlist, reachable only from Nexus3d.

## 4. Turn off the demo, configure the AI assistant

In `.env` next to `docker-compose.yml` (see `.env.example`):

```sh
NEXUS3D_DEMO=false
# optional, see ADR 0012: what is sent where is shown before each investigation
NEXUS3D_LLM_PROVIDER=anthropic
NEXUS3D_LLM_API_KEY=...
```

Then `docker compose up -d` again. Data lives in the `nexus3d-data` volume.

## Other Docker platforms

The image needs nothing but the `Dockerfile` in the repository root, so any platform
that builds a Dockerfile from Git (a PaaS, Portainer, plain Docker) runs it:

| Setting | Value |
|---|---|
| Build | `Dockerfile` in the repository root |
| Port | `8000`, plain HTTP; let the platform's proxy terminate TLS |
| Volume | `/data`: accounts, inventory, audit log. Without it, a redeploy loses them |
| `NEXUS3D_COOKIE_SECURE` | `true` when served over HTTPS |
| `NEXUS3D_FORWARDED_ALLOW_IPS` | the proxy's address, or `*` if nothing but the proxy can reach the container (see `.env.example`) |
| `NEXUS3D_CONFIG` | path of a mounted `nexus.yaml`, e.g. `/etc/nexus3d/nexus.yaml` |
| `NEXUS3D_DEMO` | `false` hides the demo |

The setup token is in the container log. With plain Docker:

```sh
docker build -t nexus3d .
docker run -d --name nexus3d -p 127.0.0.1:8000:8000 -v nexus3d-data:/data \
  -v "$PWD/config:/etc/nexus3d:ro" -e NEXUS3D_CONFIG=/etc/nexus3d/nexus.yaml \
  --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges:true \
  nexus3d
```

Reading a Docker host needs the socket proxy of section 3 beside it, with the same
allowlist, on a network only Nexus3d shares.

## Updating, backups

`git pull && docker compose up -d --build`; migrations run at start. To back up,
stop the container and copy the `nexus3d-data` volume (one SQLite database).
