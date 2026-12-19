# 0035: Where Nexus3d connects on someone's word

Status: accepted (2026-11-05). Asked for by the maintainer after a test against a real
installation (finding 1: "SSRF über HTTP/TCP-Checks"), with the rules below.

## Context

Operators add websites and checks by hand; administrators add alert channels with a
server of their own and the AI's address. Nexus3d connects to them from where it runs:
next to its socket proxy, on the host's loopback, inside the LAN, and in clouds next to
the metadata service (169.254.169.254). A check's status and response time then tell
whether a port is open there: Nexus3d becomes a port scanner from its own position. The
test reached 127.0.0.1:8000 (Nexus3d itself), `socket-proxy:2375` and the metadata
address.

## Decision

One set of rules (`nexus3d.domain.egress`) for every connection made on someone's word:
the checks of websites (HTTP, TLS) and of resources by hand (HTTP, TCP), alert channels
with a host of their own (mail server, ntfy, Gotify; also Discord, Slack and Telegram,
which are public), and the AI's base address. Not for the sources an administrator
configures for infrastructure (Docker, Proxmox, agents): those are the infrastructure.

- **Always refused:** 0.0.0.0/8 and `::`, link-local (169.254.0.0/16, fe80::/10) with
  the cloud metadata addresses (also 100.100.100.200, 168.63.129.16, fd00:ec2::254),
  multicast, 240.0.0.0/4 with broadcast, 192.0.0.0/24; Nexus3d's own port on loopback
  and on its own addresses; the compose file's internal services by name
  (`socket-proxy`) and the networks they are on (found at start from the routing table
  and the service's address). IPv4 inside IPv6 (`::ffff:…`, NAT64 `64:ff9b::…`) counts
  as that IPv4 address.
- **Administrators decide** under Settings → Security (operators cannot):
  private networks (RFC 1918, ULA, 100.64.0.0/10, and what Python counts as private,
  e.g. documentation ranges), on by default, optionally only the networks listed; this
  machine (loopback, `localhost`), off by default (Nexus3d's own port stays refused).
  `NEXUS3D_EGRESS_LAN` and `NEXUS3D_EGRESS_LOOPBACK` fix either.
- **The internet** is allowed.
- **DNS rebinding:** a name is resolved once, every answer checked, and the connection
  goes to the first allowed address: HTTP through a transport that puts that address
  into the URL and keeps the name in the `Host` header and for TLS (SNI, certificate);
  TCP and TLS checks and SMTP connect to that address the same way. No proxy from the
  environment for guarded clients (the address checked is the one used). Redirects are
  still not followed.
- **When saved**, a target the rules refuse by its literal address or name is refused
  with 422 and the reason (checks, the AI's address, mail, ntfy and Gotify servers).
  Per check, not per address (addendum 2026-12-19): a check kept as it was stays, so a
  stricter rule does not block unrelated saves; every new or changed check is refused,
  also one to an address an older check already uses. **When checked** (names can
  resolve elsewhere later), a refused target is *misconfigured: not checked: …
  (Settings → Security)*: not unknown, never down, not counted among the statuses, no
  incident and no alert; a channel says `not_allowed`.

Addendum 2026-12-19 (live test of main 1b5c255): the save-time check compared addresses
with all stored targets, so after the SSRF test on an older version new checks of
`127.0.0.1:8000`, `socket-proxy:2375` and `169.254.169.254` were saved (only `::1` and
`0.0.0.0` were new); and refused checks counted as unknown. Now per check, and the
status `misconfigured` (`Status.MISCONFIGURED`, ranked above healthy only).

## Consequences

- A local model or mail relay on the same host needs "This machine" allowed; a model
  on the LAN works by default.
- The own port is known from `NEXUS3D_PORT`; a server started on another port by hand
  (`uvicorn --port`) is not recognised as Nexus3d itself (loopback is still refused by
  default).
- Names resolved for the DNS check (resolution only, no connection) are not limited.
- Tests: `test_egress.py` (every refused category, also through a name that points at
  127.0.0.1, the connection to the checked address only, checks and channels refused,
  saving refused, administrators only, settings fixed by the operator).
