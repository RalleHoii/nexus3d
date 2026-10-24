# 0028: What if, and scenarios on the own inventory

Status: accepted (2026-10-23). Stage 2e of the phase 2 plan (`docs/phase-2/01-plan.md`
§8), approved by the maintainer on 2026-10-23 ("stage 2e approved", changing ADR 0009).
The details below are Claude's choice and open to change.

## Context

Fault simulation exists only for the bundled demo (ADR 0009): the mock connector
reports faults on request. People want to ask about their own inventory: "what is
affected if the router fails?", and to rehearse: "the router fails, half a minute later
the NAS slows down: do the alerts reach me, does the investigation find the cause?".
Nothing of this may touch the infrastructure, and simulated data must stay marked as
such everywhere (ADR 0009).

## Decision

### What if (analysis only)

- **Right click → "What if this fails?"** on any resource the user can see. The server
  answers with everything that depends on it, directly or through others (the same
  graph as incident grouping: every relation but `member_of`, from depends on to), with
  the shortest path for each, limited to the user's area. Nothing is stored and no
  incident is made.
- The 3D views focus on the resource and what it affects; the list shows them; a banner
  says how many and offers **"Rehearse this failure"**.

### Rehearsals (simulated statuses on the own inventory)

- A **simulation overlay** in the console: a resource can be given a simulated status
  (down or degraded, with a short text) for a limited time. It is written as one more
  status signal, `simulation`, flagged `simulated`, so everything that already handles
  simulated data handles it: worst status, incidents and their SIM mark, the timeline,
  alerts (sent with the "[simulated]" line), the investigation (evidence flagged
  simulated). Connectors, agents and the infrastructure are not involved at all.
- **"Rehearse this failure"**: the resource is down for 10 minutes (or until stopped).
- **Scenarios**: a named list of steps, e.g. "t+0 s router down; t+30 s nas degraded
  'slow disks'; t+120 s router healthy". Steps name resources as `<source>/<external
  id>` (as relations do in `nexus.yaml`, ADR 0016), at most 50 steps, at most an hour.
  A scenario runs for its duration (at most an hour) and then everything it set is
  cleared; **Stop** clears it at once. One rehearsal at a time.
- Scenarios are **settings** (`scenarios:` next to `sources:` and `zones:`): edited in
  the console (Simulate → Scenarios), exported and imported as YAML, changes audited.
  Operators and administrators edit, start and stop them; a scoped operator only with
  resources of their area. Everyone sees that a rehearsal runs: a banner in the header
  and the SIM marks.
- Starting and stopping are events in the timeline and in the audit log. After a
  restart, nothing simulated is left over: the overlay starts empty and its signals are
  removed.
- `NEXUS3D_SIMULATION=false` turns all of it off, as before (the endpoints answer 404).

### Limits

- At most 100 resources in the overlay at once; durations of 1 minute to 1 hour.
- What if lists at most 500 affected resources.

## Consequences

- ADR 0009's "real sources cannot be simulated" becomes "simulated statuses can be laid
  over any resource; the infrastructure is never touched". The demo's faults stay as
  they are.
- Alerts of a rehearsal reach the real channels, marked "[simulated]" (that is the
  point of rehearsing them). A rule cannot yet skip simulated alerts; this can be added
  if wanted.
- The threat model gains: a rehearsal used to hide a real outage (a simulated
  "healthy" cannot override a real failure: the worst status wins, and the overlay only
  sets down or degraded) and alert floods by rehearsals (one at a time, at most an hour,
  operators only).
- ADR 0009 flagged every incident that ever contained simulated data, "also a real
  incident a simulation touched". With rehearsals on the real inventory that would
  hide a real outage behind "[simulated]" (found in the review of stage 2e). From
  now on an incident is flagged only while nothing in it really fails (judged by the
  signals that are not simulated); a simulated incident that something real joins is
  real from then on, and a real one is never flagged. Status and incident events that
  simulated data changed stay flagged in the timeline.
- Scope (ADR 0020): a scoped user sees only the scenarios whose resources are all in
  the area and saves only those (the others are kept as they are); a running
  rehearsal that touches resources outside the area is shown as "A rehearsal",
  without names, and only someone who sees all its resources stops it.
- A rehearsal that ends by itself is audited with the actor "system".
