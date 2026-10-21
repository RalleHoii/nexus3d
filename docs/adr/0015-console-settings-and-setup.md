# 0015: Settings in the console and a setup assistant

Status: accepted (2026-10-21), extends ADR 0010, ADR 0012 and ADR 0013

## Context

Until now an installation was configured only through environment variables and
`nexus.yaml` (ADR 0013), and the first account needed a token from the server log
(ADR 0010). On hosting panels such as Coolify this means editing variables, finding
the log and mounting a file before anything useful appears. The maintainer wants a
setup like other self-hosted apps: open the address, create the account, choose what
to watch, done.

## Decision

1. **Settings live in the database, the operator's settings win.** A table
   `app_settings` holds the console's choices: demo on or off, sources (the same
   validated models as `nexus.yaml`: probes and Docker proxies), the AI assistant,
   reverse-proxy trust, and whether the setup assistant is done. Environment variables
   and `nexus.yaml` keep working and take precedence: what they set is shown as fixed
   and refused with 409 (`NEXUS3D_DEMO`, `NEXUS3D_LLM_*`,
   `NEXUS3D_FORWARDED_ALLOW_IPS`; file source names are reserved).
2. **Changes apply without a restart.** Sources and the assistant are rebuilt
   (`wiring.py`); connectors whose configuration is unchanged are kept, removed
   sources are retired, the first check of new ones starts at once. Running
   investigations keep the provider they started with.
3. **The API key is write-only.** It is stored on its own row in the database, used by
   the backend, never returned by the API, logged or written to the audit log (which
   records "new key" / "key removed"). It is not encrypted: the only place to keep an
   encryption key would be the same volume.
4. **First account: an open window, then the token.** For 15 minutes after start-up,
   while no account exists, the first visitor may create it without a token. After
   that, the token from the log is required as before. Presetting
   `NEXUS3D_SETUP_TOKEN` closes the window entirely. Chosen by the maintainer over
   "token only", accepting the risk below.
5. **HTTPS and proxies.** The session cookie gets the Secure flag whenever the request
   arrived over HTTPS, also as reported by `X-Forwarded-Proto` (a forged header can
   only add the flag). Forwarded client addresses are trusted only after the console
   says Nexus3d runs behind a reverse proxy, and then only from private and loopback
   addresses. The setup assistant preselects this when the request carried
   `X-Forwarded-For`.
6. **Setup assistant.** After the first account: demo, websites, Docker hosts, AI,
   proxy; each step saves on its own, every step can be skipped, and the same panels
   are under **Settings** later. Every change is audited (`settings_changed`).

## Consequences

- Sources can now be declared by a console user, not only by the operator's file. The
  same validation applies (http(s) only, no credentials in URLs, Docker only through a
  proxy base URL); console users are administrators (ADR 0010), who could already
  reconfigure the host they run on.
- Diagnosis tools still take only resource ids (ADR 0004, 0011): nothing a model or
  an investigation produces can add or change a source.
- A fresh installation reachable from the internet can be claimed by whoever opens it
  first within the window. Operators who expose Nexus3d before opening it themselves
  should preset `NEXUS3D_SETUP_TOKEN`.
- With proxy trust on and Nexus3d reachable from a private network without the
  proxy, a client there could choose its own address and evade sign-in throttling
  per address. The option says so; `NEXUS3D_FORWARDED_ALLOW_IPS` remains for exact
  proxy addresses.
- Docker hosts still need the socket proxy container next to Nexus3d; the console can
  point to it, not create it.
