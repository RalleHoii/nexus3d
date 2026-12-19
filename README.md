# Nexus3d

> **Status: 1.0, the first public release.** Made for home labs and small setups.
> Keep the automatic database copies (see below) before you update.

Nexus3d is a self-hosted operations console for people who run more than one
server. It shows your infrastructure (hosts, VMs, containers, websites, databases,
proxies, network devices) as a live map in 3D and as a full list, notices when
something breaks, tells you, and explains incidents with a **strictly read-only**,
evidence-based diagnosis.

![Nexus3d during a simulated database outage: the database and what depends on it turn red in the city, the incidents and the timeline fill, and everything recovers when the simulation ends](docs/screenshots/demo.gif)

- **A city of your infrastructure.** Every zone a district, every resource a building
  whose shape says what it is and whose light says how it is; failures go dark with
  a red ring, arcs show what depends on what. Also as a technical topology and as a
  full list. Four themes: Neon night, Miniature, Holo blueprint, Black and white.
- **See dependencies, not just dashboards.** Which website depends on which proxy,
  container and database, and what is affected when one of them fails.
- **Bring in what you run.** Websites (HTTP, DNS, TLS checks), Docker hosts, Proxmox
  VE with its VMs and containers, servers in other networks through a small agent
  that connects out (works behind a router, opens no port; across networks through
  Tailscale or a gateway of your own), and anything else declared by hand: routers,
  switches, NAS, VMs, with templates and zones.
- **Investigate, with evidence.** Every statement in a report links to the collected
  evidence; when the data is not conclusive, the report says so.
- **Alerts where you are.** E-mail, Discord, Slack, Telegram, ntfy, Gotify and push
  notifications in the browser, one message per outage, with maintenance windows.
- **Several people.** Viewers, operators and administrators, groups limited to zones,
  two-factor sign-in (authenticator app or passkey).
- **Read-only by construction.** Nexus3d never changes what it watches: diagnosis
  tools, connectors and the agent only know a fixed list of read operations,
  enforced in code and tests, not in a prompt.
- **AI only if you want it.** Everything works without AI, and one switch hides it
  completely. Optionally an assistant (Anthropic, OpenAI, OpenRouter, Gemini,
  Mistral, or a local model with Ollama, LM Studio or vLLM) answers questions in a
  panel on the right, writes investigation reports or turns a description of your
  setup into a proposal you review. It only reads, and the console says what is sent
  where, first.

## Quickstart

```sh
git clone https://github.com/RalleHoii/nexus3d.git && cd nexus3d
docker compose up -d   # pulls the signed image; then open http://127.0.0.1:8000
```

Or build it yourself from the checkout (another platform, your own changes):

```sh
docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build
```

Create the first account within 15 minutes of the start (later: the setup token
from `docker compose logs nexus3d`). A setup assistant asks what to watch and which
AI assistant to use, if any; the demo shows a fictional infrastructure until you
switch it off. For remote access put a TLS reverse proxy in front.

More: [docs/quickstart.md](docs/quickstart.md) (Docker hosts, the agent, alerts,
accounts, backups, other platforms) and [`.env.example`](.env.example) for every
setting that can be fixed by the operator.

### Your data

Everything lives in one SQLite database in the `nexus3d-data` volume. Nexus3d copies
it once a day and keeps the newest seven; how often, how many and in which folder
(for example a mounted NAS) is set in Settings → Backup. Secrets in it (AI key, channel tokens,
authenticator secrets) are encrypted with a key kept next to it. Keep a copy of both
elsewhere. Exports of the configuration (Settings → Backup) never contain secrets.

## Development

Requirements: Python 3.13 with [uv](https://docs.astral.sh/uv/), Node.js 22 with
pnpm 10, Go 1.27 for the agent.

```sh
make setup   # install backend and frontend dependencies
make dev     # backend on http://127.0.0.1:8000, frontend on http://127.0.0.1:5173
make check   # all linters, type checks and tests (backend, frontend, agent)
make e2e     # end-to-end tests in Chromium
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the workflow,
[`docs/adr/`](docs/adr/) for architecture decisions and
[`docs/security/threat-model.md`](docs/security/threat-model.md) for the threat model.

## Security

Please do not report vulnerabilities in public issues. See [SECURITY.md](SECURITY.md).

## License

[Apache License 2.0](LICENSE)
