# 0031: Proxmox connector

Status: accepted (2026-10-24). Approved by the maintainer ("Proxmox connector: yes").
The details are Claude's choice and open to change. Not yet tried against a real
Proxmox: tested against recorded-shape answers and a local HTTPS server.

## Context

Many self-hosters run Proxmox VE. Its VMs and containers appeared only when declared by
hand or when an agent ran inside them. Proxmox has an API and API tokens with roles,
among them the read-only `PVEAuditor`.

## Decision

- A source kind `proxmox`: the API's base URL (HTTPS only), a token ID
  (`user@realm!name`), an optional certificate authority in PEM, a zone.
- **Read only, twice over:** the quickstart creates a token for a user with only
  `PVEAuditor`; and the connector sends only `GET` to two fixed paths,
  `/api2/json/version` and `/api2/json/cluster/resources` (nodes, VMs, LXC with status,
  CPU and memory in one answer). No path comes from a user or from the infrastructure;
  redirects are not followed.
- **The token's secret** is stored encrypted like the AI key (ADR 0022), set with
  `PUT /api/v1/settings/sources/{name}/token` (administrators), never returned, never
  exported, sealed again with a new key. It is **bound to the address, token ID and
  certificate** it was entered with: changing any of them, removing the source or
  importing settings without it drops the secret (every write of the settings, also
  imports and the command line), so it can never be sent to another address. A new
  secret rebuilds the source. Proxmox sources are added in the console only, not in
  `nexus.yaml` (their secret lives in the console).
- **TLS:** the system's certificate authorities, or exactly the one pasted (Proxmox's
  own CA at `/etc/pve/pve-root-ca.pem`). No "skip verification": the token would go to
  whoever answers. No proxy or certificate settings from the environment.
- **Answers:** at most 16 MB; anything that is not `{"data": [...]}` fails the sync
  as invalid data instead of being taken for an empty cluster; non-finite numbers are
  dropped; odd entries and duplicates are left out.
- **Mapping:** node → host (`node/<name>`), qemu → vm (`qemu/<vmid>`), lxc → container
  (`lxc/<vmid>`), runs on its node; templates and storage left out. Status: node online
  healthy, offline down; guest running healthy, stopped down (paused or suspended,
  if Proxmox reports them there, degraded; to confirm on a real Proxmox). Load (ADR 0018): CPU as Proxmox's share times the guest's cores, memory and its
  maximum, only while running. Everything in the answer is untrusted: only typed,
  expected fields, bounded (2000 entries).
- A missing or refused token makes the source fail with "auth", like any source.

## Consequences

- Proxmox appears in the city like Docker hosts, with load; incidents follow "runs on".
- A token without `PVEAuditor` on `/` sees less; Nexus3d shows what it gets.
- Storage, backups and HA state are not read yet; they can follow with more fixed paths.

## Addendum (2026-10-30, maintainer's report from a real Proxmox VE 9)

**Proxmox's own CA.** Python 3.13 verifies certificates strictly by RFC 5280
(`ssl.VERIFY_X509_STRICT` in `ssl.create_default_context`). Proxmox's cluster CA
(`/etc/pve/pve-root-ca.pem`, made with OpenSSL's `v3_ca`: critical `CA:TRUE` and key
identifiers) carries no `keyUsage` extension, so every sync failed with "CA cert does
not include key usage extension". Decision, approved by the maintainer: **only when a CA
is pasted**, that one flag is cleared on the context built for it. Still checked: the
chain up to exactly the pasted CA (no system CA, no other), validity dates and the host
name or address. Still no "skip verification". Without a pasted CA nothing changes
(the system's trust store, as before).

**A refused certificate is not "unreachable".** A TLS failure now has its own sync code
`tls`, with OpenSSL's reason (a fixed string of the library; addresses it quotes are
left out), e.g. "certificate rejected: CA cert does not include key usage extension".
The same reasoning names TLS failures of probes. Agents connect to the console, the
console does not connect to them.

**Zone.** Nodes, VMs and containers take the zone chosen in the form (a new host
proposes its own name); without one they stand in "cross-zone". One zone per node was
not taken: zones decide who sees what (ADR 0020) and come from the configuration, never
from names the infrastructure reports.
