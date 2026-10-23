# 0020: Roles, groups scoped to zones, and accounts

Status: accepted (2026-10-23, proposed 2026-10-22), supersedes "No roles yet" in ADR 0010; direction
approved in the phase 2 plan (`docs/phase-2/01-plan.md` §5, decision 3)

## Context

Every account has been an administrator (ADR 0010). The maintainer wants several
people on one installation: administrators, people who look after part of the
inventory, and people who only look, each seeing only the zones they are meant to
see. Portainer (roles per environment group) and Grafana (viewer, editor, admin;
folders as a boundary) are the models. A scope that only the UI applies is no scope:
every answer of the server must already be filtered.

## Decision

### Roles

| Role | May |
|---|---|
| `viewer` | read what is in its scope; its own account (password, 2FA, sessions) |
| `operator` | as viewer, plus change the inventory in its scope (resources by hand, websites, relations, zones, bulk actions, templates), start and cancel investigations, start and stop the demo's fault simulation |
| `admin` | everything: settings (sources, Docker hosts, AI, proxy, demo, export, import), accounts, groups, invitations |

Existing accounts become `admin`. The role is checked on the server for every route;
a test walks every route of the API with every role (the permission matrix).

### Groups and scope

- A group has a name and a scope: all zones, or a list of zones. A zone in the list
  includes its child zones (ADR 0017). A user's scope is the union of its groups'
  scopes. Admins always see everything. A viewer or operator without a group sees
  nothing (nothing is visible by accident).
- A resource is in scope when its zone is. Resources without a zone are visible only
  with the scope "all zones".
- Renaming a zone renames it in every group, so nobody loses or gains access by a
  rename; deleting a zone removes it from groups.
- **Every answer is filtered on the server** for a scoped user: topology, resources,
  relations, sources (only those with a visible resource), zones, incidents (only
  those with a visible member; members, impacted and events filtered; a title naming
  a hidden origin is replaced), events and the live stream (per client),
  investigations (see below), audit (only administrators see everyone's entries,
  everyone else their own), and the console settings (only the inventory entries in
  scope; no Docker hosts, no files). The demo's fault simulation names resources of
  every zone, so it and its events are only for users who see everything.
- A relation to a resource outside the scope is shown as "outside your area": the
  other end's id is replaced by the nil UUID and no name is sent.
- **Changes are scoped too.** An operator changes only entries whose zone is in its
  scope, may only move them into zones of its scope, may only refer to resources it
  can see, and creates zones only inside its scope. This is checked once, on the
  result of every change (before and after compared), so every way of changing is
  covered; a change that would touch anything else is refused without names.
- **Investigations run inside the user's scope**: the run's tool scope (ADR 0011) is
  the intersection of the dependency subgraph and the visible resources, and tools
  neither name nor walk through resources outside it. The run stores the zones of the
  user who started it; it is shown to another user only when those zones lie within
  that user's. Runs of users who see everything are shown only to such users.

### Accounts

- **Invitations** instead of passwords set by others: an admin creates a one-time link
  (random 256 bits, only its hash stored, valid 72 hours, used once) with role and
  groups; the invitee chooses username and password.
- Admins can change role and groups, **disable** an account (its sessions end at
  once) and delete it. The last active admin cannot be demoted, disabled or deleted.
- **Sessions** record when and from which address they started and when they were
  last used; users see and end their own, admins anyone's.
- **Passwords** follow NIST SP 800-63B: at least 12 characters, up to 1024, any
  characters (normalised NFKC), no composition rules, refused when equal to the
  username or on a small built-in list of very common passwords. Changing one's
  password needs the current one and ends the other sessions.
- Changes to accounts, groups and invitations are audited; tokens and passwords are
  never logged.

## Consequences

- Filtering costs one query per answer (the visible resource ids); the live stream
  filters per client and batch.
- A resource without a zone is invisible to scoped users; operators who must see
  such resources need a group with all zones, or the resource needs a zone.
- The diagnosis of a scoped user can miss a cause outside its scope; the report then
  names what it could not see as "no evidence", never the hidden resource.
- Logs of a visible resource are its own data and may mention other systems by name;
  they are shown as they are (redacted, ADR 0004).
- OIDC (Authentik, Authelia, Keycloak) can later map claims to roles and groups.
