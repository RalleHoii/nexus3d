# 0029: Flapping: reopened incidents and a flapping mark

Status: accepted (2026-10-24). Approved by the maintainer ("flap damping": yes); the
method is Claude's choice and open to change. Changes the incident life cycle of
ADR 0009.

## Context

A resource that fails and recovers on every sync opened and resolved a new incident
each time (ADR 0009). The timeline filled with incidents, the 500 kept resolved
incidents were used up quickly, and the history of one problem was spread over many.
Alerts already wait for a rule's delay (ADR 0023), incidents did not.

Holding an incident open for a while after recovery was considered and left out: a
recovery would show late, and stopping a simulation or a rehearsal would not end its
incident at once, which people rely on.

## Decision

- **Reopen:** when a failure comes back within **10 minutes** of its incident's end,
  the incident is opened again instead of a new one: first the one whose suspected
  origin is the failure's origin, then the one sharing the most members (as open
  incidents are matched). One event `incident_reopened` (no "updated" in the same
  round); members and history kept; `opened_at` stays the first opening. It starts
  over as real or simulated by what fails now: a rehearsal never makes a reopened real
  incident look real, nor the reverse. Later than 10 minutes, a failure is a new
  incident.
- **Flapping mark:** a resource whose status changed **five times or more in the last
  30 minutes** is marked `flapping` in every view (list, table, details), counted from
  the status events already stored; simulated changes (rehearsals, the demo's faults)
  do not count. It is information, not a status: it changes neither incidents nor
  alerts.
- Alerts are unchanged: a reopened incident is an open incident again with a new
  alert; a rule's delay absorbs flaps shorter than it, longer ones still send a
  message and its end each time.

## Consequences

- One incident for one flapping problem; the timeline says "Incident reopened".
- The mark costs one grouped query over the last 30 minutes of status events per
  view; events are pruned as before.
- Both numbers are constants (`REOPEN_WINDOW`, `FLAP_WINDOW`, `FLAP_CHANGES`); they can
  become settings if needed.

## Addendum (2026-11-03, maintainer's homelab: a website "down" for 30 s, with an incident)

A single failed check made a website, DNS record, certificate or check by hand down and
opened an incident. Decided at the maintainer's request:

- **A second try:** a check that fails is tried once more after 3 seconds; only when
  both fail is the round a failure ("on the second try" when the second one works).
- **Confirmed in a row:** a target is down only after **2** failed rounds in a row
  (`confirm_after`, 1 to 10, per probe source and per endpoint, and per manual source).
  Until then it is *degraded, unconfirmed*: shown as such in every view, but it counts
  as healthy for incidents, alerts, the history and flapping, and makes no status
  event. A round that works starts the count again.
- **Last checks:** the details list the last ten checks of a resource with time,
  duration, the second try and the reason, kept in memory only
  (`GET /resources/{id}/checks`).
- With flapping: an unconfirmed failure is no status change, so short blips neither
  reopen incidents nor count towards the flapping mark; a target that fails every
  other round never reaches "down" with the default of 2 and is only shown as
  unconfirmed (its last checks tell the pattern). Connectors that report a status of
  their own (Docker, Proxmox, agents) are unchanged: the source tells what it sees.
- Cost: a confirmed outage shows one round later (about 30 s with the default
  interval), plus 3 s for the second try.
