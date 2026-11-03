# 0017: Modelling by hand: typed relations, zones as objects, tags

Status: accepted (2026-10-23, proposed 2026-10-21), extends ADR 0016; direction approved in the phase 2 plan
(`docs/phase-2/01-plan.md` §3, §10)

## Context

Hand-made resources (ADR 0016) could only declare `depends_on`. The maintainer wants
to connect devices, build a host with containers or a hypervisor with VMs, model a
network and manage zones, with several ways to each action. The domain already knows
typed relations (`RelationType`), and zones were plain names on resources.

## Options

1. A relation list per source (`relations: [{from, type, to}]`). One form for every
   type, but a second way to say what `depends_on` already says, and the YAML stops
   reading like the inventory.
2. One field per relation type on the resource (`runs_on`, `connects_to`,
   `member_of`), next to `depends_on`. Chosen: the file reads like the network, and
   older files stay valid as they are.
3. Zones only as names (status quo) or zones as objects in the settings. Chosen: as
   objects, but a resource still names its zone, so a zone that is not declared keeps
   working and nothing breaks for discovered resources.

## Decision

1. **Relations by hand.** A resource declared by hand has, all optional:
   `depends_on` (list), `runs_on` (one reference: a resource runs on one host),
   `connects_to` (list) and `member_of` (list). References are written as before:
   a name in the same source or `<source>/<external id>`. They are checked like
   dependencies (known names in the same source, no reference to itself, unique,
   at most 50 per list); the bound of 5000 counts every relation declared by hand.
   `member_of` does not pass a failure on (ADR 0009); the other types do.
2. **Format.** The format stays `version: 1`: every new field is optional and
   omitted when empty, so older documents read the same and exports without the new
   features look as before. An older server refuses a document that uses them
   (unknown field) instead of dropping them silently.
3. **Connecting in the views.** A relation is stored with the resource it starts at.
   It starts at a resource declared by hand and may point at any resource, also a
   discovered one or one of `nexus.yaml`; discovered resources and the operator's
   file are never changed. `POST /inventory/relations` takes the start (source and
   name), the type and the other end (source and external id) and writes the
   reference itself; `runs_on` replaces what it ran on before. `DELETE` removes one
   and returns its place, so Undo restores it exactly. The UI preselects the type
   that fits (`runs_on` for a workload on a host or VM, `connects_to` for a device
   on a device, `member_of` for a network, otherwise `depends_on`).
4. **Templates** are prefilled forms for several resources ("Docker host with
   containers", "Proxmox with VMs", "Router, switches and access points"). They are
   added as one change (`POST /inventory/manual/many`): all or none.
5. **Zones as objects.** The console's settings hold `zones` (name, colour from
   `#rrggbb`, description, parent zone; at most four deep, no cycles, at most 500).
   A zone listed by `GET /zones` is declared or named by a resource. Renaming a
   zone follows it through every source of the console: the zone of resources,
   websites, sources (also Docker hosts) and child zones. Sources the console does
   not manage (the demo, `nexus.yaml`) keep their zone; the answer names them. A zone
   is deleted only when empty, or after moving what is in it to another zone. Zone
   names travel in the body and the query, never in the URL path. Zones are part of
   the export (`zones:`); in `nexus.yaml` only `sources` apply, as before. Changing a
   zone that does not exist answers 404; a parent zone must exist (a zone named only
   by resources becomes an object when it gets a child). A zone used only by the demo
   or `nexus.yaml` can lose its declaration; their resources keep the name. Undo of a
   deletion is offered only when nothing moved (no resources, no child zones).
6. **Tags** on resources declared by hand and on websites: lowercase, `a-z0-9_.:-`,
   up to 40 characters, at most 20, unique. They are stored with the resource
   (migration 0009) and shown in the views. Tags on discovered resources need a
   place outside their source and are left for the alert rules (2c).
7. **Networks.** A network's `subnet` and `vlan` are written one way when they are a
   network (`192.0.2.7/24` becomes `192.0.2.0/24`) and a VLAN number (1 to 4094);
   other values stay free text, as they were before, so older files keep loading.
   The console's form checks both fields when they are entered. Members are
   `member_of`.
8. **Bulk actions** (zone, tag, untag, delete) on resources of the console run as
   one change with one audit entry; the answer carries everything needed to undo it
   (`POST /inventory/batch/undo`). Like a single restore, an undo only puts back
   references to the resources it restored itself; what was taken in the meantime is
   skipped, and a removed source returns to its place in the list.
9. **Every change is validated as it will be read.** Changes are assembled from the
   stored settings and checked again in full before they are stored, so no way of
   changing (single, many, relations, bulk, undo, zones) can store what the next
   start would refuse or drop (independent review, finding F1).

## Consequences

- A console administrator can relate a hand-made resource to anything in the
  inventory; incident grouping and investigations follow these relations like
  discovered ones. No new reach into infrastructure: relations are data, and checks
  still come only from declared addresses (ADR 0016).
- Discovered resources cannot start a relation in the console (e.g. a container
  depending on a NAS): connect from the hand-made end instead. The AI proposals (2d)
  follow the same rule.
- Zone renames do not reach the demo or `nexus.yaml`; their resources stay in the old
  zone, which then exists only as a name.
- The city view (M8b) can use `runs_on` for floors and annexes and `member_of` for
  avenues.

## Addendum (2026-10-31, maintainer's homelab test): what a Docker host runs on

The LXC "mgmt01" of the Proxmox source and the Docker source on that LXC were two
unrelated objects, so a failing node never reached the containers. Decided at the
maintainer's request:

- A Docker source (and an agent's server) has an optional **`runs_on`**: the node, VM
  or LXC of another source it is, as `<source>/<external id>` (e.g. `pve/lxc/100`).
  Its Docker host then runs on that guest, a relation declared like those of ADR 0016
  (kept in line with the inventory, left out while the guest is missing). Incidents and
  investigations follow the chain container → Docker host → LXC → node.
- The two stay **two resources**, linked, not merged: each source keeps reporting its
  own; a merge would mix two sources' signals and break when either changes.
- The console **proposes** the guest named like the host the Docker API reports ("Is
  it mgmt01 (LXC · pve)?") and links it only on a yes; never by itself. Matching by
  address is not possible: the Proxmox connector reads no guest addresses (ADR 0031,
  two fixed paths).
- **Zones by default:** a source without a zone gives its resources a zone: for a
  Docker host that runs on a guest, the zone of the guest's source (so its containers
  stand in the guest's district); otherwise its own name. Docker, agent, Proxmox and
  probe sources; a zone that is set is never replaced, and manual resources keep their
  own. Zone names decide who sees what (ADR 0020): a group scoped to a zone named like
  a source sees that source's resources.

## Addendum (2026-11-03, maintainer's homelab test): one resource, not two

Linked, the guest and its Docker host still showed twice ("mgmt01 · mgmt01"), in the
list, the city, search, incidents and alerts. Decided at the maintainer's request,
replacing "two resources, linked, not merged" above:

- A Docker host (or an agent's server) with `runs_on` is **one resource** with that
  guest, unless its source says `merged: false`. Inside there are still two records,
  each kept by its own source (so neither source's changes break the other); the
  Docker host's is marked `merged_into` the guest (migration 0027, set from the
  declared `runs_on` after every sync, cleared when it is undone). Existing installs
  with a `runs_on` are merged by the first evaluation after the update.
- **What it is** comes from Proxmox: id, name, type, zone. **Docker adds** its signals
  (marked "via <source>") and details: the Docker version, how many containers and
  networks run on it. The detail panel lists both sources.
- **Status:** down when Proxmox reports the guest stopped; degraded when the guest
  runs and Docker's signals fail or cannot be read (a part's failure is at most
  degraded); otherwise as the guest. "Stale" counts the guest's own reading only.
- Everything that shows or counts resources sees one: the list, the city and the
  topology, search (it searches what the views show), incidents (the dependency graph
  reads a part's relations as the guest's), alerts and their scopes. A part's own
  page answers 404; its relations are shown as the guest's, and one between the two is
  left out.
- **Undo:** untick "One resource with it" under Settings → Docker (`merged: false`), or
  remove `runs_on`: the next round shows two resources again, with their history.
