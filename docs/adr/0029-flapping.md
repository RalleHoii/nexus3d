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
  and that incident had the same suspected origin (or shares a member), the incident
  is opened again instead of a new one: the event `incident_reopened`, its members and
  history kept. Later than that, a failure is a new incident.
- **Flapping mark:** a resource whose status changed **five times or more in the last
  30 minutes** is marked `flapping` in every view (list, table, details), counted from
  the status events already stored. It is information, not a status: it changes
  neither incidents nor alerts.
- Alerts are unchanged: a reopened incident is an open incident again, and a rule's
  delay keeps a message from going out on every change.

## Consequences

- One incident for one flapping problem; the timeline says "Incident reopened".
- The mark costs one grouped query over the last 30 minutes of status events per
  view; events are pruned as before.
- Both numbers are constants (`REOPEN_WINDOW`, `FLAP_WINDOW`, `FLAP_CHANGES`); they can
  become settings if needed.
