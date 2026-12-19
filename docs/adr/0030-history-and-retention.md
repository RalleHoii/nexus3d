# 0030: History and retention

Status: accepted (2026-10-24). Approved by the maintainer ("history with retention:
yes; evidence 90 days, audit 365 days as proposed"). Changes ADR 0003 ("no time
series persisted"). The details are Claude's choice and open to change.

## Context

"Was the shop down last night?" had no answer: Nexus3d kept only the latest
observation per signal (ADR 0003) and events up to a count. Load (ADR 0018 addendum)
was shown only as it is now. Meanwhile investigations, their evidence and tool calls,
and the audit log grew without end.

## Decision

### History, in the same database

- **Status changes** (`status_history`): one row whenever a resource's overall status
  changes, or whether only simulated data makes it (so a real outage under a
  rehearsal counts), written by the incident evaluation; one for a resource without
  any (databases from before the history); "unknown" when a resource is removed, its
  history starting again when it comes back. Kept 35 days; the newest change before
  that is kept per resource, so a window always starts with a status. Known gap: the
  time Nexus3d itself is not running counts as the last status.
- **Availability** over 24 hours, 7 and 30 days: the share of known time the resource
  was up. Healthy and degraded count as up (it answers), down as down; unknown and
  simulated time are not counted. No known time: no number.
- **Load** (`load_history`): readings in five-minute steps as sums and counts (an
  average per step), recorded with each round from what the agents and the demo
  report; kept 7 days.
- `GET /api/v1/resources/{id}/history`: availability, the day's statuses (neighbours
  of one status joined, at most 200 parts) and the day's load, in the user's area; one
  read of the month, the week and the day cut from it. The detail panel shows three numbers, a 24-hour status
  strip (each part as wide as it lasted, with its times on hover and the time down
  in words) and a CPU line with the value under the pointer and a table view.

### Retention, once a day

- Investigations (finished runs) with their evidence and tool calls, also those of the
  chat: **90 days** (`NEXUS3D_RETENTION_INVESTIGATIONS_DAYS`, 0: for ever).
- The audit log: **365 days** (`NEXUS3D_RETENTION_AUDIT_DAYS`, 0: for ever). The audit
  log was "never deleted"; now it is deleted only by this rule, and each pruning
  writes one audit entry (actor `system`) with what went.
- Status changes 35 days, load 7 days, events and resolved incidents by count as
  before.
- The first pruning runs five minutes after the start, then every 24 hours, in
  batches of 2000 rows per kind, each in a transaction of its own. A run goes with its
  evidence and tool calls whenever they were collected; evidence of a run still kept
  stays; the chat's evidence goes by its age.

## Consequences

- ADR 0003's "no time series" becomes "a compact status history and five-minute load
  in SQLite"; no Prometheus or other service. A history row is written only on a
  change, so an installation of a few hundred resources adds little.
- Copies of the database (backups) keep what retention removed until they rotate.
- The retention periods are server settings, not console settings; a console setting
  can follow if wanted.

## Addendum (2026-12-19): what else grew without end

Proposed in the hardening pass (2026-10-30), built before 1.0 at the maintainer's
request. The daily pruning also deletes:

- **Resources removed from their source more than 30 days ago**, with their status
  history, load, samples, relations, incident memberships and silences (the database
  deletes those with the resource). Docker containers with random names otherwise
  piled up for ever. A resource that comes back later starts afresh. A resource shown
  as one of these (`merged_into`) is shown on its own again.
- **Repeat messages of an alert**: the newest 50 per alert and channel are kept. The
  first message (`firing`), `worse` and `resolved` messages are not repeats and stay;
  queued repeats are never deleted. A 1-minute repeat made 43,000 rows a month per
  channel.
- **Invitations** used, or expired unused, more than 30 days ago.

Each kind counts in the audit entry the pruning writes. These periods are fixed, not
settings.
