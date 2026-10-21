# Running Nexus3d on Coolify

Coolify builds Nexus3d from your Git repository with the Docker Compose build pack,
puts its proxy (with HTTPS) in front and keeps the data in a volume. Tested locally
with the same compose files, run the way Coolify runs them
(`docker compose --project-directory . -f deploy/coolify/docker-compose.yml`); Coolify
itself has not been part of the tests yet.

## 1. Create the resource

1. In Coolify: your project → **+ New** → your repository. The repository is private,
   so use the GitHub App or a deploy key Coolify offers. Pick the branch to deploy;
   until the next release reaches `main`, that is `dev`.
2. **General → Build pipeline:**
   - **Build strategy:** Compose
   - **Base Directory:** `/`
   - **Docker Compose Location:**
     - `/deploy/coolify/docker-compose.yml`: Nexus3d only (demo, probes)
     - `/deploy/coolify/docker-compose.docker.yml`: also reads the Docker host Coolify
       runs on, through the restricted proxy (ADR 0014)
   - Enable **Preserve repository during deployment**: the containers mount
     `config/` (and the proxy's allowlist) from the repository.
3. **Domains:** add a domain for the service `nexus3d` with the internal port, e.g.
   `https://nexus.example.com:8000`. Do not add `ports:`; Coolify's proxy routes the
   domain to the container.
4. **Deploy.**

## 2. First sign-in

Coolify generates the setup token: **Environment Variables** →
`SERVICE_PASSWORD_64_SETUPTOKEN`. Open your domain, enter the token and create the
first account. After that the token is useless.

## 3. Configure

| Variable (Environment Variables) | Purpose |
|---|---|
| `NEXUS3D_DEMO` | `false` hides the fictional demo scenario |
| `NEXUS3D_LLM_PROVIDER`, `NEXUS3D_LLM_API_KEY`, `NEXUS3D_LLM_MODEL`, `NEXUS3D_LLM_BASE_URL` | Optional AI assistant (ADR 0012), off by default |

Sources (probes, the Docker host) live in `config/nexus.yaml` in your repository; see
[quickstart](quickstart.md). With the `.docker.yml` variant, declare the host:

```yaml
sources:
  - name: coolify-host
    kind: docker
    url: http://socket-proxy:2375
```

Commit, then **Redeploy**.

## Notes

- The compose files set `NEXUS3D_COOKIE_SECURE=true` (HTTPS through Coolify's proxy)
  and trust the proxy's `X-Forwarded-For`, so sign-in throttling sees real client
  addresses. The container has no published port, so only the proxy can reach it.
  Keep it that way: with **Connect to predefined network** enabled, or another
  container (e.g. a tunnel) on the same network, that container could send its own
  `X-Forwarded-For` and evade the sign-in throttling.
- Reading the Coolify host means Nexus3d sees Coolify's own containers too (names,
  images, state, logs). Nothing else: the proxy refuses every other Docker API call.
- Backups: the `nexus3d-data` volume holds one SQLite database.
