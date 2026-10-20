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
- A failing resource can be **explained** by a failing resource it
  transitively depends on (`member_of` excluded), also through healthy
  resources in between, if that one started failing no later: a failure cannot
  be caused by one that began later.
- Failing resources without such an explanation are **origins**. Every other
  failing resource joins the group of the newest origin that explains it, so
  every resource is in exactly one group and incidents never merge through a
  shared dependent. One group is one incident; its origin is the **suspected
  origin**. This is a topology heuristic and labelled as such; the diagnosis
  workflow (M4/M5) establishes causes with evidence.
- A group continues the open incident with the same suspected origin,
  otherwise the one sharing the most members; unmatched open incidents
  resolve. Members that moved to another incident are removed; recovered
  members stay as history. Severity is the current worst status. Title:
  "<origin> <status> · N affected". Resolved incidents are pruned to the
  newest 500.
- **Possibly impacted** (blast radius): resources that depend on a failing
  member but are not failing themselves.

### Live updates

New events are pushed via Server-Sent Events (`/api/v1/events/stream`) from an
in-process broadcaster with a bounded queue per client (at most 50 streams,
then 503); a client that falls behind gets a `resync` message and a client
that reconnects refetches. Event ids are UUIDv7 with a per-process monotonic
counter, so events of one evaluation keep their order. The frontend refetches its live queries on any
message (batched) and keeps 15 s polling as a fallback.

### Fault simulation

- Faults are defined in the mock scenario (five in the demo: database outage,
  expired certificate, proxy misrouting, mesh partition, full disk), each with
  the ground-truth `expected_origin`. They override signals of the **mock
  connector only**; real sources cannot be simulated.
- The API sees only a `SimulationController` protocol; the implementation sits
  in the composition root, so the API still never imports connectors.
- Simulated observations carry a `simulated` flag down to each status signal.
  Status events caused or undone by simulated data, simulation start/stop
  events and every incident that ever contained simulated data are flagged
  `simulated` (sticky, also for a real incident a simulation touched). The UI
  shows a permanent banner and a "sim" badge on signals, incidents and events.
- Toggling a fault happens inside the same critical section as the refresh
  that applies it; if that refresh fails, the API answers 503.
- `NEXUS3D_SIMULATION=false` switches it off (endpoints return 404).
- The simulation endpoints change state; they will require authentication once
  it exists (M4).

## Consequences

The fault scenarios double as the golden scenarios for evaluating the
diagnosis later. The grouping heuristic can still group too much or too little;
its output is explicitly not a diagnosis.
