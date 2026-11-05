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

- **A second try:** a check whose failure would confirm "down" is tried once more after
  3 seconds; only when both fail is it down ("on the second try" when the second one
  works). Changed on 2026-11-04 (CI): at first every failure was tried twice, so a
  check against an address that does not answer held up its round for twice its time
  limit plus the pause, and a new resource appeared after 20 s or more. A first
  failure is unconfirmed anyway and needs no second try. And on 2026-11-05: only a
  quick failure (under 2 s: refused, reset) gets the second try; one that waited out
  its time limit does not, since a blip is unlikely and a second try would hold up
  the round, and every settings change waiting behind it, as long again. Revised the
  same day (finding 2 of the test against a real installation: time-outs cause most
  false alarms, and one was down without a second try): a time-out gets its second
  try at once with a **3 s** limit, paid from a budget of **15 s per round** of one
  source; without budget left, one more failed round confirms instead. A quick failure
  keeps the pause and the full limit. Either way it stays *degraded, unconfirmed*
  (no alert) until confirmed.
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

## Addendum (2026-11-03, maintainer's homelab: Nexus3d's own network as the cause)

When the network at Nexus3d itself fails, every check fails at once: each website,
each source, an incident and a message for each. That is one cause. Decided at the
maintainer's request:

- **Suspicion:** after a round of reading, most outside checks (probe sources: at
  least 2, more than half failed, unconfirmed failures included) *and* at least one
  local source failed (a source that could not be reached, `unreachable` or `timeout`,
  or a manual source with most checks failing). Without outside checks: every one of
  at least two local sources. The demo never counts.
- **Self-test, before anything is marked down:** the default gateway (from
  `/proc/net/route`, a TCP connection to port 53, where a refusal is an answer), DNS
  (up to three names of the probed sites) and, if set, `NEXUS3D_SELF_TEST_TARGET`
  (`host:port`, e.g. the router's web port). Each part passes, fails or cannot tell
  (no answer in time: a firewall may drop it). Only a clear failure counts; if the
  self-test passes or cannot tell, the outage is real and shown as usual.
- **Then:** the round's new failures become *unknown* ("not checked: Nexus3d cannot
  reach its targets"), not down; what was failing before stays as it was, so its
  incident neither ends nor is told as resolved. One incident "Nexus3d cannot reach
  its targets" (`cause: observer`, migration 0026) holds what could not be checked;
  it is kept apart from the grouping by topology and resolved by the first round
  without the outage. Rehearsal steps leave it alone.
- **One message:** incident rules fire once for it (when a member is in their
  scope); source rules say nothing of sources that cannot be read while it is open.
- **Timeline:** three or more status changes (or source reads) of the same kind
  within a minute are one row that opens.
- Cost: one extra query over the round's samples per round; the self-test (at most
  2 s per part, run together) only when a round is suspicious.
