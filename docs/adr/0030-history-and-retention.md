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
  changes, written by the incident evaluation, flagged `simulated` when only
  simulated data makes it differ from what is observed. Kept 35 days; the newest
  change before that is kept per resource, so a window always starts with a status.
- **Availability** over 24 hours, 7 and 30 days: the share of known time the resource
  was up. Healthy and degraded count as up (it answers), down as down; unknown and
  simulated time are not counted. No known time: no number.
- **Load** (`load_history`): readings in five-minute steps as sums and counts (an
  average per step), recorded with each round from what the agents and the demo
  report; kept 7 days.
- `GET /api/v1/resources/{id}/history`: availability, the day's statuses and the day's
  load, in the user's area. The detail panel shows three numbers, a 24-hour status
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
- The first pruning runs five minutes after the start, then every 24 hours.

## Consequences

- ADR 0003's "no time series" becomes "a compact status history and five-minute load
  in SQLite"; no Prometheus or other service. A history row is written only on a
  change, so an installation of a few hundred resources adds little.
- Copies of the database (backups) keep what retention removed until they rotate.
- The retention periods are server settings, not console settings; a console setting
  can follow if wanted.
