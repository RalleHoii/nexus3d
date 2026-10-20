"""Turn status changes into events and incidents.

Grouping rule: two failing resources (``down`` or ``degraded``) belong to the same
incident if one transitively depends on the other, also through healthy
resources in between (a website behind a healthy proxy that calls a failed
database), and the dependent one did not start failing earlier: a failure
cannot have been caused by one that began later.

The suspected origin is a failing member that depends on no other failing
member, by topology alone; finding the actual cause is the job of the diagnosis
workflow, not of this module.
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
from nexus3d.inventory.queries import current_statuses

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


def _group(
    graph: DependencyGraph, since: Mapping[uuid.UUID, datetime]
) -> tuple[list[set[uuid.UUID]], dict[uuid.UUID, set[uuid.UUID]]]:
    """Components of failing resources and, per resource, the failing dependencies
    that may explain it (those that started failing no later than it did)."""
    failing = set(since)
    failing_deps = {
        n: {d for d in _dependency_closure(graph, n) & failing if since[d] <= since[n]}
        for n in failing
    }
    parent = {n: n for n in failing}

    def find(n: uuid.UUID) -> uuid.UUID:
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n

    for n, deps in failing_deps.items():
        for d in deps:
            parent[find(n)] = find(d)
    groups: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for n in failing:
        groups[find(n)].add(n)
    return list(groups.values()), failing_deps


def _origin(
    component: set[uuid.UUID],
    failing_deps: Mapping[uuid.UUID, set[uuid.UUID]],
    statuses: Mapping[uuid.UUID, Status],
    names: Mapping[uuid.UUID, str],
) -> uuid.UUID:
    """A member with no failing dependency. Ties: worse status, then more failing
    members depending on it, then name. A dependency cycle falls back to all."""
    candidates = [n for n in component if not failing_deps[n]]
    pool = candidates or list(component)

    def rank(n: uuid.UUID) -> tuple[int, int, str]:
        dependents = sum(1 for m in component if n in failing_deps[m])
        return (-_SEVERITY.get(statuses[n], 0), -dependents, names.get(n, ""))

    return min(pool, key=rank)


def _title(origin_name: str, origin_status: Status, size: int) -> str:
    title = f"{origin_name} {origin_status.value}"
    return title if size == 1 else f"{title} · {size - 1} affected"


def evaluate(session: Session, now: datetime, *, simulated: bool = False) -> list[EventRow]:
    """Compare current statuses with the last evaluation; update incidents.

    Returns the events created (already added to the session). The first time a
    resource is evaluated no status event is emitted: its previous state is unknown.
    """
    statuses = current_statuses(session, now)
    resources = {
        r.id: r for r in session.scalars(select(ResourceRow).where(ResourceRow.id.in_(statuses)))
    }
    names = {rid: r.name for rid, r in resources.items()}
    graph = load_graph(session)
    events: list[EventRow] = []

    def emit(kind: EventKind, **fields: object) -> None:
        event = EventRow(at=now, kind=kind, simulated=simulated, **fields)
        session.add(event)
        events.append(event)

    since: dict[uuid.UUID, datetime] = {}
    for rid, status in statuses.items():
        row = resources[rid]
        if row.last_status is not None and row.last_status != status:
            emit(
                EventKind.STATUS_CHANGED,
                resource_id=rid,
                from_status=row.last_status,
                to_status=status,
            )
        if status in FAILING:
            if row.failing_since is None or row.last_status not in FAILING:
                row.failing_since = now
            since[rid] = row.failing_since
        else:
            row.failing_since = None
        row.last_status = status

    components, failing_deps = _group(graph, since)

    open_incidents = list(
        session.scalars(select(IncidentRow).where(IncidentRow.state == IncidentState.OPEN))
    )
    members: dict[uuid.UUID, dict[uuid.UUID, IncidentMemberRow]] = {
        incident.id: {
            m.resource_id: m
            for m in session.scalars(
                select(IncidentMemberRow).where(IncidentMemberRow.incident_id == incident.id)
            )
        }
        for incident in open_incidents
    }

    # Match each component to the open incident sharing the most failing members.
    unmatched = {i.id: i for i in open_incidents}
    for component in sorted(components, key=len, reverse=True):
        best = max(
            unmatched.values(),
            key=lambda i: len(component & members[i.id].keys()),
            default=None,
        )
        incident = best if best is not None and component & members[best.id].keys() else None
        origin = _origin(component, failing_deps, statuses, names)
        worst = max((statuses[n] for n in component), key=_SEVERITY.__getitem__)
        title = _title(names.get(origin, "unknown"), statuses[origin], len(component))

        if incident is None:
            incident = IncidentRow(
                title=title,
                state=IncidentState.OPEN,
                severity=worst,
                simulated=simulated,
                opened_at=now,
                updated_at=now,
            )
            session.add(incident)
            session.flush()
            members[incident.id] = {}
            emit(
                EventKind.INCIDENT_OPENED,
                incident_id=incident.id,
                resource_id=origin,
                to_status=worst,
                detail=title,
            )
        else:
            del unmatched[incident.id]
            grew = bool(component - members[incident.id].keys())
            if grew or incident.title != title:
                emit(
                    EventKind.INCIDENT_UPDATED,
                    incident_id=incident.id,
                    resource_id=origin,
                    to_status=worst,
                    detail=title,
                )
            incident.title = title
            incident.updated_at = now
            if _SEVERITY[worst] > _SEVERITY.get(incident.severity, 0):
                incident.severity = worst

        current = members[incident.id]
        for rid, member in current.items():
            member.role = MemberRole.SUSPECTED_ORIGIN if rid == origin else MemberRole.AFFECTED
            member.status = statuses.get(rid, Status.UNKNOWN)
        for rid in component - current.keys():
            member = IncidentMemberRow(
                incident_id=incident.id,
                resource_id=rid,
                role=MemberRole.SUSPECTED_ORIGIN if rid == origin else MemberRole.AFFECTED,
                status=statuses[rid],
                joined_at=now,
            )
            session.add(member)
            current[rid] = member

    for incident in unmatched.values():
        incident.state = IncidentState.RESOLVED
        incident.resolved_at = now
        incident.updated_at = now
        for rid, member in members[incident.id].items():
            member.status = statuses.get(rid, Status.UNKNOWN)
        emit(EventKind.INCIDENT_RESOLVED, incident_id=incident.id, detail=incident.title)

    session.flush()
    return events
