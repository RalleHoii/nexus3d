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
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus3d.domain import EventKind, IncidentState, MemberRole, Status, propagates
from nexus3d.history.models import StatusChangeRow
from nexus3d.incidents.models import EventRow, IncidentMemberRow, IncidentRow
from nexus3d.inventory.models import RelationRow, ResourceRow
from nexus3d.inventory.queries import current_state, merges

FAILING = frozenset({Status.DOWN, Status.DEGRADED})
REOPEN_WINDOW = timedelta(minutes=10)
"""A failure back this soon after its incident ended reopens it instead of opening a
new one, so a flapping resource keeps one incident (ADR 0029)."""
_SEVERITY = {Status.DOWN: 2, Status.DEGRADED: 1}


@dataclass(frozen=True, slots=True)
class DependencyGraph:
    depends_on: Mapping[uuid.UUID, frozenset[uuid.UUID]]
    """resource -> resources it depends on (failure of those can affect it)."""
    dependents: Mapping[uuid.UUID, frozenset[uuid.UUID]]
    """resource -> resources that depend on it."""


def load_graph(session: Session) -> DependencyGraph:
    """What depends on what; a part (a Docker host shown as its guest) stands for the
    resource it is part of."""
    merged = merges(session)
    out: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    into: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for rel in session.scalars(select(RelationRow)):
        a, b = merged.resolve(rel.from_id), merged.resolve(rel.to_id)
        if propagates(rel.type) and a != b:
            out[a].add(b)
            into[b].add(a)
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


def dependency_closure(graph: DependencyGraph, node: uuid.UUID) -> set[uuid.UUID]:
    """Everything ``node`` transitively depends on (excluding itself)."""
    seen: set[uuid.UUID] = set()
    queue = deque([node])
    while queue:
        for dep in graph.depends_on.get(queue.popleft(), ()):
            if dep not in seen and dep != node:
                seen.add(dep)
                queue.append(dep)
    return seen


def _components(graph: DependencyGraph) -> list[list[uuid.UUID]]:
    """Strongly connected components of the dependency graph (resources that depend on
    each other in a cycle), each listed after all components it depends on. Tarjan's
    algorithm without recursion, so long chains cannot exhaust the stack."""
    index: dict[uuid.UUID, int] = {}
    low: dict[uuid.UUID, int] = {}
    stack: list[uuid.UUID] = []
    on_stack: set[uuid.UUID] = set()
    components: list[list[uuid.UUID]] = []

    def visit(node: uuid.UUID) -> Iterator[uuid.UUID]:
        index[node] = low[node] = len(index)
        stack.append(node)
        on_stack.add(node)
        return iter(graph.depends_on.get(node, ()))

    for root in graph.depends_on:
        if root in index:
            continue
        work = [(root, visit(root))]
        while work:
            node, children = work[-1]
            for child in children:
                if child not in index:
                    work.append((child, visit(child)))
                    break
                if child in on_stack:
                    low[node] = min(low[node], index[child])
            else:
                work.pop()
                if work:
                    parent = work[-1][0]
                    low[parent] = min(low[parent], low[node])
                if low[node] == index[node]:
                    component: list[uuid.UUID] = []
                    while True:
                        member = stack.pop()
                        on_stack.discard(member)
                        component.append(member)
                        if member == node:
                            break
                    components.append(component)
    return components


@dataclass(frozen=True, slots=True)
class FailingReach:
    """Which failing resources each failing resource transitively depends on, as bit
    sets over ``order`` (bit ``i`` stands for ``order[i]``)."""

    order: list[uuid.UUID]
    masks: dict[uuid.UUID, int]
    component_of: dict[uuid.UUID, int]
    """Resources in one dependency cycle share a component."""

    def members(self, mask: int) -> set[uuid.UUID]:
        found = set()
        while mask:
            lowest = mask & -mask
            found.add(self.order[lowest.bit_length() - 1])
            mask ^= lowest
        return found


def failing_dependencies(graph: DependencyGraph, failing: Iterable[uuid.UUID]) -> FailingReach:
    """One pass over the components with bit sets, instead of one graph walk per failing
    resource: thousands of failing resources with many dependencies stay fast."""
    order = list(dict.fromkeys(failing))
    bit = {n: 1 << i for i, n in enumerate(order)}
    component_of: dict[uuid.UUID, int] = {}
    below: list[int] = []  # failing resources strictly below a component
    inside: list[int] = []  # failing resources in a component
    sizes: list[int] = []
    for ci, component in enumerate(_components(graph)):
        for n in component:
            component_of[n] = ci
        mask = 0
        for n in component:
            for d in graph.depends_on.get(n, ()):
                cd = component_of[d]
                if cd != ci:
                    mask |= below[cd] | inside[cd]
        below.append(mask)
        inside.append(sum(bit.get(n, 0) for n in component))
        sizes.append(len(component))
    masks: dict[uuid.UUID, int] = {}
    for n in order:
        if n not in component_of:
            masks[n] = 0
            continue
        c = component_of[n]
        masks[n] = (below[c] | (inside[c] if sizes[c] > 1 else 0)) & ~bit[n]
    return FailingReach(order=order, masks=masks, component_of=component_of)


def _assign(
    graph: DependencyGraph,
    since: Mapping[uuid.UUID, datetime],
    statuses: Mapping[uuid.UUID, Status],
    names: Mapping[uuid.UUID, str],
) -> dict[uuid.UUID, set[uuid.UUID]]:
    """Group failing resources by origin; every resource ends up in exactly one group.

    A failing dependency can explain a failure only if it started failing no later.
    Origins are failing resources with no such dependency. Resources that depend on
    each other in a cycle and started failing together form one origin (one incident,
    not one per member). A resource explained by several origins joins the newest one
    (the most recent change is the likeliest trigger), so incidents never merge
    through a shared dependent.
    """
    # Bits in order of failing since: "failing no later than n" is a prefix of bits.
    by_since = sorted(since, key=lambda n: (since[n], str(n)))
    reach = failing_dependencies(graph, by_since)
    no_later: dict[uuid.UUID, int] = {}
    end = len(by_since)
    for i in range(len(by_since) - 1, -1, -1):
        if i + 1 < len(by_since) and since[by_since[i + 1]] != since[by_since[i]]:
            end = i + 1
        no_later[by_since[i]] = (1 << end) - 1
    explained_by = {n: reach.masks[n] & no_later[n] for n in by_since}
    bit = {n: 1 << i for i, n in enumerate(by_since)}

    together: dict[tuple[object, datetime], list[uuid.UUID]] = defaultdict(list)
    for n in by_since:
        together[(reach.component_of.get(n, n), since[n])].append(n)
    origin_of: dict[uuid.UUID, uuid.UUID] = {}
    origin_bits = 0
    groups: dict[uuid.UUID, set[uuid.UUID]] = {}
    for members in together.values():
        mask = sum(bit[n] for n in members)
        if all(explained_by[n] & ~mask == 0 for n in members):
            origin = min(
                members, key=lambda o: (-_SEVERITY.get(statuses[o], 0), names.get(o, ""), str(o))
            )
            groups[origin] = set(members)
            origin_of.update(dict.fromkeys(members, origin))
            origin_bits |= mask
    for n in sorted(set(since) - origin_of.keys(), key=lambda r: names.get(r, "")):
        candidates = {origin_of[d] for d in reach.members(explained_by[n] & origin_bits)}
        if not candidates:  # cannot happen (explanations are transitive); stay safe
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


def _reopenable(
    session: Session, groups: Mapping[uuid.UUID, set[uuid.UUID]], now: datetime
) -> dict[uuid.UUID, IncidentRow]:
    """Incidents that ended within the reopen window, for the groups no open incident
    took: first the one whose suspected origin is the group's origin, then the one
    sharing the most members (as open incidents are matched)."""
    if not groups:
        return {}
    wanted = set().union(*groups.values())
    rows = session.execute(
        select(IncidentMemberRow, IncidentRow)
        .join(IncidentRow, IncidentRow.id == IncidentMemberRow.incident_id)
        .where(
            IncidentRow.state == IncidentState.RESOLVED,
            IncidentRow.cause.is_(None),
            IncidentRow.resolved_at >= now - REOPEN_WINDOW,
            IncidentMemberRow.resource_id.in_(wanted),
        )
    )
    candidates: dict[uuid.UUID, IncidentRow] = {}
    origin_of: dict[uuid.UUID, uuid.UUID] = {}
    by_incident: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for member, incident in rows:
        candidates[incident.id] = incident
        by_incident[incident.id].add(member.resource_id)
        if member.role is MemberRole.SUSPECTED_ORIGIN:
            origin_of[incident.id] = member.resource_id
    found: dict[uuid.UUID, IncidentRow] = {}
    taken: set[uuid.UUID] = set()
    newest_first = sorted(origin_of, key=lambda i: candidates[i].resolved_at or now, reverse=True)
    for origin in groups:
        for incident_id in newest_first:
            if origin_of[incident_id] == origin and incident_id not in taken:
                found[origin] = candidates[incident_id]
                taken.add(incident_id)
                break
    for origin in sorted(set(groups) - found.keys(), key=lambda o: -len(groups[o])):
        best = max(
            (i for i in candidates if i not in taken),
            key=lambda i: (len(groups[origin] & by_incident[i]), candidates[i].resolved_at),
            default=None,
        )
        if best is not None and groups[origin] & by_incident[best]:
            found[origin] = candidates[best]
            taken.add(best)
    return found


def _close_history_of_removed(session: Session, now: datetime) -> None:
    """A removed resource's history ends with "unknown"; if it comes back, its first
    evaluation starts it again (no status event for that)."""
    for row in session.scalars(
        select(ResourceRow).where(
            ResourceRow.removed_at.is_not(None), ResourceRow.last_status.is_not(None)
        )
    ):
        session.add(
            StatusChangeRow(resource_id=row.id, at=now, status=Status.UNKNOWN, simulated=False)
        )
        row.last_status = None
        row.last_simulated = False
        row.failing_since = None


def _last_history_flags(session: Session, ids: list[uuid.UUID]) -> dict[uuid.UUID, bool]:
    """Whether the latest history row of each resource was simulated."""
    flags: dict[uuid.UUID, bool] = {}
    for rid in ids:
        latest = session.scalars(
            select(StatusChangeRow.simulated)
            .where(StatusChangeRow.resource_id == rid)
            .order_by(StatusChangeRow.at.desc(), StatusChangeRow.id.desc())
            .limit(1)
        ).first()
        if latest is not None:
            flags[rid] = latest
    return flags


def evaluate(session: Session, now: datetime) -> list[EventRow]:
    """Compare current statuses with the last evaluation; update incidents.

    Returns the events created (already added to the session). The first time a
    resource is evaluated no status event is emitted: its previous state is unknown.
    Status changes touched by simulated data are flagged ``simulated``. An incident is
    flagged only while nothing in it really fails: a simulated failure next to a real
    one never makes the real one look simulated (threat model T29), and a simulated
    incident that something real joins is real from then on.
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
    by_simulation: set[uuid.UUID] = set()
    """Resources whose status simulated data changes now, or has changed."""
    _close_history_of_removed(session, now)
    # The history behind availability (ADR 0030): a row on every change of the status
    # or of whether only simulated data makes it; and one for a resource without any
    # (a database from before the history, a resource back after removal).
    with_history = set(
        session.scalars(
            select(StatusChangeRow.resource_id)
            .where(StatusChangeRow.resource_id.in_(list(state)))
            .group_by(StatusChangeRow.resource_id)
        )
    )
    involved = [
        rid for rid, current in state.items() if current.simulated or resources[rid].last_simulated
    ]
    last_flag = _last_history_flags(session, involved)
    for rid, current in state.items():
        row = resources[rid]
        if current.simulated or row.last_simulated:
            by_simulation.add(rid)
        flag = current.simulated and current.status != current.observed
        if (
            row.last_status != current.status
            or rid not in with_history
            or last_flag.get(rid, flag) != flag
        ):
            session.add(
                StatusChangeRow(resource_id=rid, at=now, status=current.status, simulated=flag)
            )
        if (
            row.last_status is not None
            and row.last_status != current.status
            # "Unknown" to "none" (a network after the update) tells nothing.
            and {row.last_status, current.status} != {Status.UNKNOWN, Status.NONE}
        ):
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
        for i in session.scalars(
            select(IncidentRow).where(
                IncidentRow.state == IncidentState.OPEN, IncidentRow.cause.is_(None)
            )
        )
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

    reopen = _reopenable(session, {o: g for o, g in groups.items() if o not in matched}, now)
    for origin in sorted(groups, key=lambda o: names.get(o, "")):
        group = groups[origin]
        worst = max((statuses[n] for n in group), key=_SEVERITY.__getitem__)
        title = _title(names.get(origin, "unknown"), statuses[origin], len(group))
        # Simulated only if no member fails by what is really observed; its events are
        # flagged also when simulated data changed a real incident.
        only_simulated = not any(state[n].observed in FAILING for n in group)
        touched = bool(group & by_simulation)
        incident = matched.get(origin)
        reopened = False

        if incident is None:
            incident = reopen.get(origin)
            if incident is not None:
                reopened = True
                incident.state = IncidentState.OPEN
                incident.resolved_at = None
                incident.title = title
                incident.severity = worst
                # It starts over: real or simulated by what fails now (a rehearsal
                # never makes a reopened real incident look real, nor the reverse).
                incident.simulated = only_simulated
                incident.updated_at = now
                members[incident.id] = {
                    m.resource_id: m
                    for m in session.scalars(
                        select(IncidentMemberRow).where(
                            IncidentMemberRow.incident_id == incident.id
                        )
                    )
                }
                emit(
                    EventKind.INCIDENT_REOPENED,
                    simulated=incident.simulated or touched,
                    incident_id=incident.id,
                    resource_id=origin,
                    to_status=worst,
                    detail=title,
                )
        if incident is None:
            incident = IncidentRow(
                title=title,
                state=IncidentState.OPEN,
                severity=worst,
                simulated=only_simulated,
                opened_at=now,
                updated_at=now,
            )
            session.add(incident)
            session.flush()
            emit(
                EventKind.INCIDENT_OPENED,
                simulated=incident.simulated or touched,
                incident_id=incident.id,
                resource_id=origin,
                to_status=worst,
                detail=title,
            )
        elif not reopened:
            incident.simulated = incident.simulated and only_simulated
            grew = bool(group - members[incident.id].keys())
            if grew or incident.title != title or incident.severity != worst:
                emit(
                    EventKind.INCIDENT_UPDATED,
                    simulated=incident.simulated or touched,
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
            simulated=incident.simulated or bool(members[incident.id].keys() & by_simulation),
            incident_id=incident.id,
            detail=incident.title,
        )

    session.flush()
    return events


OBSERVER = "observer"
OBSERVER_TITLE = "Nexus3d cannot reach its targets"


def track_observer(
    session: Session, now: datetime, affected: set[uuid.UUID] | None, reasons: Sequence[str] = ()
) -> list[EventRow]:
    """The one incident of an observer outage (ADR 0029 addendum): open while
    ``affected`` is given, with those resources as members ("unknown": they could not
    be checked); resolved once it is None. Kept apart from the grouping by topology."""
    events: list[EventRow] = []
    incident = session.scalars(
        select(IncidentRow).where(
            IncidentRow.state == IncidentState.OPEN, IncidentRow.cause == OBSERVER
        )
    ).first()

    def emit(
        row: IncidentRow, kind: EventKind, detail: str, to_status: Status | None = None
    ) -> None:
        event = EventRow(at=now, kind=kind, incident_id=row.id, to_status=to_status, detail=detail)
        session.add(event)
        events.append(event)

    if affected is None:
        if incident is not None:
            incident.state = IncidentState.RESOLVED
            incident.resolved_at = now
            incident.updated_at = now
            emit(incident, EventKind.INCIDENT_RESOLVED, incident.title)
        return events
    why = f"{OBSERVER_TITLE} ({', '.join(reasons)})" if reasons else OBSERVER_TITLE
    if incident is None:
        incident = IncidentRow(
            title=OBSERVER_TITLE,
            state=IncidentState.OPEN,
            severity=Status.DOWN,
            simulated=False,
            opened_at=now,
            updated_at=now,
            cause=OBSERVER,
        )
        session.add(incident)
        session.flush()
        emit(incident, EventKind.INCIDENT_OPENED, why, Status.DOWN)
    incident.updated_at = now
    known = set(
        session.scalars(
            select(IncidentMemberRow.resource_id).where(
                IncidentMemberRow.incident_id == incident.id
            )
        )
    )
    for rid in sorted(affected - known):
        session.add(
            IncidentMemberRow(
                incident_id=incident.id,
                resource_id=rid,
                role=MemberRole.AFFECTED,
                status=Status.UNKNOWN,
                joined_at=now,
            )
        )
    session.flush()
    return events
