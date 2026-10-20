# 0009: Incident detection, timeline and fault simulation

Status: accepted (2026-10-20)

## Context

Operators need to see that something broke, what belongs together and how it
developed, before any diagnosis runs. Demos and tests need reproducible
failures without touching real systems.

## Decision

### Events

After every refresh (periodic sync, simulation change) the stored inventory is
evaluated. A change of a resource's effective status (stale counts as
`unknown`) becomes a `status_changed` event. Further events: incident opened,
updated, resolved; source sync failed or recovered; simulation started or
stopped. The first evaluation of a resource emits no event (its previous state
is unknown). Events are pruned to the newest 5000.

### Incidents

- Only `down` and `degraded` open incidents; `unknown` (missing or stale data)
  does not.
- Two failing resources belong to the same incident if one transitively
  depends on the other (`member_of` excluded), also through healthy resources
  in between, **and** the dependent one did not start failing earlier: a
  failure cannot be caused by one that began later. This keeps a pre-existing
  problem from being absorbed by a new outage.
- The **suspected origin** is a member without failing dependencies; ties are
  broken by severity, number of dependent failing members, name. It is a
  topology heuristic and labelled as such; the diagnosis workflow (M4/M5)
  establishes causes with evidence.
- A group is matched to the open incident sharing the most members; unmatched
  open incidents resolve. Title: "<origin> <status> · N affected".
- **Possibly impacted** (blast radius): resources that depend on a failing
  member but are not failing themselves.

### Live updates

New events are pushed via Server-Sent Events (`/api/v1/events/stream`) from an
in-process broadcaster with a bounded queue per client; a client that falls
behind gets a `resync` message. The frontend refetches its live queries on any
message (batched) and keeps 15 s polling as a fallback.

### Fault simulation

- Faults are defined in the mock scenario (five in the demo: database outage,
  expired certificate, proxy misrouting, mesh partition, full disk), each with
  the ground-truth `expected_origin`. They override signals of the **mock
  connector only**; real sources cannot be simulated.
- The API sees only a `SimulationController` protocol; the implementation sits
  in the composition root, so the API still never imports connectors.
- Everything produced while a fault is active is flagged `simulated`. The UI
  shows a permanent banner and a "sim" badge on simulated incidents and events.
- `NEXUS3D_SIMULATION=false` switches it off (endpoints return 404).
- The simulation endpoints change state; they will require authentication once
  it exists (M4).

## Consequences

The fault scenarios double as the golden scenarios for evaluating the
diagnosis later. The grouping heuristic can still group too much or too little;
its output is explicitly not a diagnosis.
