# 0016: Inventory by hand, export and import

Status: accepted (2026-10-21), extends ADR 0013 and ADR 0015

## Context

Not everything can be discovered: routers, switches, a NAS or a service without an
API. The maintainer wants Nexus3d usable without any agent or Docker access, and the
whole configuration exportable and importable (backups, moving an installation,
keeping it in Git).

## Decision

1. **A source kind `manual`** (in `nexus.yaml` and in the console) declares resources
   with type, zone, attributes and dependencies. A new resource type `device` covers
   routers, switches, access points and printers. Attributes are bounded (20 keys,
   200 characters) and keys that look like credentials are refused.
2. **Status only from a check, never assumed.** A resource may have one check:
   - HTTP `GET`, reading the status line only, without following redirects (the
     probe's check);
   - TCP connect to a port, closed at once without sending anything.
   ICMP ping is left out: it needs raw sockets (`NET_RAW`) in the container. Without a
   check the status stays unknown.
3. **Declared dependencies, also across sources.** `depends_on` names a resource of
   the same source or `<source>/<external id>` of another one. After every sync they
   are resolved against the inventory (`RelationOrigin.DECLARED`); a reference to a
   resource that is not present is left out until it appears. This lifts ADR 0013's
   "no relations across sources" for declared dependencies.
4. **One format.** The export is a `nexus.yaml` with `version: 1` and `settings`
   (demo, proxy trust, AI provider without its key). The same file can be imported,
   edited, kept in Git or mounted as `nexus.yaml`, where only `sources` apply.
5. **Never secrets.** API keys, accounts and sessions are not exported. A stored key
   survives an import only when the provider and the address stay the same (the rule
   of ADR 0015, finding 1 of its review).
6. **Imports are untrusted input:**
   - parsed with limits: 1 MiB, nesting depth 12, no YAML anchors or aliases, safe tags
     only;
   - validated with the same models as everything else;
   - previewed as a diff (added, changed, removed, settings, notes);
   - applied as a whole or not at all, merging or replacing;
   - audited.
   Settings fixed by the operator are left as they are, and names used by `nexus.yaml`
   or the demo are refused.
7. **Command line:** `nexus3d export [-o file]` and `nexus3d import file [--replace]
   [--dry-run]` use the same code. A running server applies a command-line import at
   its next start.

## Consequences

- A console user can make Nexus3d open TCP connections to any host and port they
  declare. That is the same trust as probe URLs (ADR 0015: console users are
  administrators). Nothing is sent over such a connection, and diagnosis tools still
  take only resource ids (ADR 0004).
- The incident detection and the investigation follow declared dependencies like
  discovered ones, so an outage of a device declared by hand explains its dependents.
- An export reveals the topology (names, addresses, ports). It contains no secrets,
  but it should be stored like any other description of one's infrastructure.
