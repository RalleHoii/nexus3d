"""Turn status changes into events and incidents.

Grouping rule (ADR 0009): a failing resource (``down`` or ``degraded``) can be
explained by a failing resource it transitively depends on, also through healthy
resources in between, if that one started failing no later. Failing resources
without such an explanation are origins; every other failing resource joins the
group of the newest origin that explains it. One group is one incident.

The suspected origin comes from topology alone; finding the actual cause is the
job of the diagnosis workflow, not of this module.
"""

import uuid
from collections import defaultdict, deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus3d.domain import EventKind, IncidentState, MemberRole, Status, propagates
from nexus3d.incidents.models import EventRow, IncidentMemberRow, IncidentRow
from nexus3d.inventory.models import RelationRow, ResourceRow
from nexus3d.inventory.queries import current_state

FAILING = frozenset({Status.DOWN, Status.DEGRADED})
_SEVERITY = {Status.DOWN: 2, Status.DEGRADED: 1}


@dataclass(frozen=True, slots=True)
class DependencyGraph:
    depends_on: Mapping[uuid.UUID, frozenset[uuid.UUID]]
    """resource -> resources it depends on (failure of those can affect it)."""
    dependents: Mapping[uuid.UUID, frozenset[uuid.UUID]]
    """resource -> resources that depend on it."""


def load_graph(session: Session) -> DependencyGraph:
    out: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    into: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for rel in session.scalars(select(RelationRow)):
        if propagates(rel.type):
            out[rel.from_id].add(rel.to_id)
            into[rel.to_id].add(rel.from_id)
    return DependencyGraph(
        depends_on={k: frozenset(v) for k, v in out.items()},
        dependents={k: frozenset(v) for k, v in into.items()},
    )


def blast_radius(graph: DependencyGraph, failing: Iterable[uuid.UUID]) -> set[uuid.UUID]:
    """Resources that transitively depend on any failing resource (excluding those)."""
    start = set(failing)
    seen = set(start)
    queue = deque(start)
    while queue:
        node = queue.popleft()
        for dependent in graph.dependents.get(node, ()):
            if dependent not in seen:
                seen.add(dependent)
                queue.append(dependent)
    return seen - start


def _dependency_closure(graph: DependencyGraph, node: uuid.UUID) -> set[uuid.UUID]:
    """Everything ``node`` transitively depends on (excluding itself)."""
    seen: set[uuid.UUID] = set()
    queue = deque([node])
    while queue:
        for dep in graph.depends_on.get(queue.popleft(), ()):
            if dep not in seen and dep != node:
                seen.add(dep)
                queue.append(dep)
    return seen


def _assign(
    graph: DependencyGraph,
    since: Mapping[uuid.UUID, datetime],
    statuses: Mapping[uuid.UUID, Status],
    names: Mapping[uuid.UUID, str],
) -> dict[uuid.UUID, set[uuid.UUID]]:
    """Group failing resources by origin; every resource ends up in exactly one group.

    A failing dependency can explain a failure only if it started failing no later.
    Origins are failing resources with no such dependency. A resource explained by
    several origins joins the newest one (the most recent change is the likeliest
    trigger), so incidents never merge through a shared dependent.
    """
    failing = set(since)
    explained_by = {
        n: {d for d in _dependency_closure(graph, n) & failing if since[d] <= since[n]}
        for n in failing
    }
    origins = {n for n, deps in explained_by.items() if not deps}
    groups: dict[uuid.UUID, set[uuid.UUID]] = {o: {o} for o in origins}
    for n in sorted(failing - origins, key=lambda r: names.get(r, "")):
        candidates = explained_by[n] & origins
        if not candidates:  # only explained through a dependency cycle
            groups[n] = {n}
            continue
        origin = max(
            candidates,
            key=lambda o: (since[o], _SEVERITY.get(statuses[o], 0), names.get(o, "")),
        )
        groups[origin].add(n)
    return groups


def _title(origin_name: str, origin_status: Status, size: int) -> str:
    title = f"{origin_name} {origin_status.value}"
    return title if size == 1 else f"{title} · {size - 1} affected"


def evaluate(session: Session, now: datetime) -> list[EventRow]:
    """Compare current statuses with the last evaluation; update incidents.

    Returns the events created (already added to the session). The first time a
    resource is evaluated no status event is emitted: its previous state is unknown.
    Anything touched by simulated data is flagged ``simulated``; an incident that
    ever contained simulated data stays flagged.
    """
    state = current_state(session, now)
    statuses = {rid: s.status for rid, s in state.items()}
    resources = {
        r.id: r for r in session.scalars(select(ResourceRow).where(ResourceRow.id.in_(state)))
    }
    names = {rid: r.name for rid, r in resources.items()}
    graph = load_graph(session)
    events: list[EventRow] = []

    def emit(kind: EventKind, simulated: bool, **fields: object) -> None:
        event = EventRow(at=now, kind=kind, simulated=simulated, **fields)
        session.add(event)
        events.append(event)

    since: dict[uuid.UUID, datetime] = {}
    for rid, current in state.items():
        row = resources[rid]
        if row.last_status is not None and row.last_status != current.status:
            emit(
                EventKind.STATUS_CHANGED,
                # Also flag the change that undoes a simulated status.
                simulated=current.simulated or bool(row.last_simulated),
                resource_id=rid,
                from_status=row.last_status,
                to_status=current.status,
            )
        if current.status in FAILING:
            if row.failing_since is None or row.last_status not in FAILING:
                row.failing_since = now
            since[rid] = row.failing_since
        else:
            row.failing_since = None
        row.last_status = current.status
        row.last_simulated = current.simulated

    groups = _assign(graph, since, statuses, names)
    group_of = {member: origin for origin, group in groups.items() for member in group}

    open_incidents = {
        i.id: i
        for i in session.scalars(select(IncidentRow).where(IncidentRow.state == IncidentState.OPEN))
    }
    members: dict[uuid.UUID, dict[uuid.UUID, IncidentMemberRow]] = defaultdict(dict)
    for m in session.scalars(
        select(IncidentMemberRow).where(IncidentMemberRow.incident_id.in_(open_incidents))
    ):
        members[m.incident_id][m.resource_id] = m

    # Match groups to open incidents: first by unchanged origin, then by overlap.
    matched: dict[uuid.UUID, IncidentRow] = {}
    available = dict(open_incidents)
    for origin in groups:
        for incident_id in list(available):
            member = members[incident_id].get(origin)
            if member is not None and member.role == MemberRole.SUSPECTED_ORIGIN:
                matched[origin] = available.pop(incident_id)
                break
    for origin in sorted(set(groups) - matched.keys(), key=lambda o: -len(groups[o])):
        best = max(
            available.values(),
            key=lambda i: len(groups[origin] & members[i.id].keys()),
            default=None,
        )
        if best is not None and groups[origin] & members[best.id].keys():
            matched[origin] = available.pop(best.id)

    for origin in sorted(groups, key=lambda o: names.get(o, "")):
        group = groups[origin]
        worst = max((statuses[n] for n in group), key=_SEVERITY.__getitem__)
        title = _title(names.get(origin, "unknown"), statuses[origin], len(group))
        touched_by_simulation = any(state[n].simulated for n in group)
        incident = matched.get(origin)

        if incident is None:
            incident = IncidentRow(
                title=title,
                state=IncidentState.OPEN,
                severity=worst,
                simulated=touched_by_simulation,
                opened_at=now,
                updated_at=now,
            )
            session.add(incident)
            session.flush()
            emit(
                EventKind.INCIDENT_OPENED,
                simulated=incident.simulated,
                incident_id=incident.id,
                resource_id=origin,
                to_status=worst,
                detail=title,
            )
        else:
            incident.simulated = incident.simulated or touched_by_simulation
            grew = bool(group - members[incident.id].keys())
            if grew or incident.title != title or incident.severity != worst:
                emit(
                    EventKind.INCIDENT_UPDATED,
                    simulated=incident.simulated,
                    incident_id=incident.id,
                    resource_id=origin,
                    to_status=worst,
                    detail=title,
                )
            incident.title = title
            incident.severity = worst  # current, so it recovers when a fault ends
            incident.updated_at = now

        existing = members[incident.id]
        for rid, member in list(existing.items()):
            if rid in group:
                continue
            if rid in group_of:  # now failing as part of another incident
                session.delete(member)
                del existing[rid]
            else:  # recovered (or no data): keep as history
                member.role = MemberRole.AFFECTED
                member.status = statuses.get(rid, Status.UNKNOWN)
        for rid in group:
            role = MemberRole.SUSPECTED_ORIGIN if rid == origin else MemberRole.AFFECTED
            member = existing.get(rid)
            if member is None:
                member = IncidentMemberRow(
                    incident_id=incident.id,
                    resource_id=rid,
                    role=role,
                    status=statuses[rid],
                    joined_at=now,
                )
                session.add(member)
                existing[rid] = member
            member.role = role
            member.status = statuses[rid]

    for incident in available.values():
        incident.state = IncidentState.RESOLVED
        incident.resolved_at = now
        incident.updated_at = now
        for rid, member in members[incident.id].items():
            member.status = statuses.get(rid, Status.UNKNOWN)
        emit(
            EventKind.INCIDENT_RESOLVED,
            simulated=incident.simulated,
            incident_id=incident.id,
            detail=incident.title,
        )

    session.flush()
    return events
