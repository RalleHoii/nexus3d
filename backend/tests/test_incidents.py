import random
import time
import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from nexus3d.connectors.base import (
    InventorySnapshot,
    RelationRecord,
    ResourceRecord,
    StatusObservation,
)
from nexus3d.db import SessionFactory, transaction
from nexus3d.domain import EventKind, IncidentState, MemberRole, RelationType, ResourceType, Status
from nexus3d.domain.clock import FixedClock
from nexus3d.incidents import queries
from nexus3d.incidents.detection import (
    DependencyGraph,
    _assign,
    dependency_closure,
    evaluate,
    failing_dependencies,
)
from nexus3d.incidents.models import EventRow
from nexus3d.inventory.models import ResourceRow
from nexus3d.inventory.queries import get_resource, get_topology, list_resources
from nexus3d.inventory.sync import apply_sync, ensure_source
from nexus3d.rehearsal.overlay import Overlay, Simulated

# web -> proxy -> app -> db ; other is unrelated
SNAPSHOT = InventorySnapshot(
    resources=[
        ResourceRecord(external_id=n, type=ResourceType.SERVICE, name=n)
        for n in ("web", "proxy", "app", "db", "other")
    ],
    relations=[
        RelationRecord("web", "proxy", RelationType.ROUTES_TO),
        RelationRecord("proxy", "app", RelationType.ROUTES_TO),
        RelationRecord("app", "db", RelationType.CONNECTS_TO),
    ],
)


def _observe(statuses: dict[str, Status], at: datetime) -> Sequence[StatusObservation]:
    return [
        StatusObservation(n, "availability", statuses.get(n, Status.HEALTHY), at, 120)
        for n in ("web", "proxy", "app", "db", "other")
    ]


def _step(
    factory: SessionFactory, clock: FixedClock, statuses: dict[str, Status]
) -> list[EventRow]:
    with transaction(factory) as session:
        source = ensure_source(session, "test", "fake", clock.now())
        apply_sync(session, source, SNAPSHOT, _observe(statuses, clock.now()), clock.now())
        events = evaluate(session, clock.now())
        session.expunge_all()
    clock.set(clock.now() + timedelta(seconds=10))
    return events


def _kinds(events: Sequence[EventRow]) -> list[EventKind]:
    return [e.kind for e in events]


def _ids(factory: SessionFactory) -> dict[str, str]:
    with factory() as session:
        return {r.name: str(r.id) for r in session.scalars(select(ResourceRow))}


def test_first_evaluation_emits_no_status_events(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    assert _step(session_factory, clock, {}) == []


def test_failure_chain_through_healthy_resources_is_one_incident(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _step(session_factory, clock, {})

    events = _step(session_factory, clock, {"db": Status.DOWN, "web": Status.DEGRADED})

    assert _kinds(events).count(EventKind.STATUS_CHANGED) == 2
    assert _kinds(events).count(EventKind.INCIDENT_OPENED) == 1
    with session_factory() as session:
        [incident] = queries.list_incidents(session, state=IncidentState.OPEN)
        assert incident.title == "db down · 1 affected"
        assert incident.severity == Status.DOWN
        assert str(incident.suspected_origin_id) == _ids(session_factory)["db"]
        detail = queries.get_incident(session, incident.id)
        assert detail is not None
        roles = {m.resource_name: m.role for m in detail.members}
        assert roles == {"db": MemberRole.SUSPECTED_ORIGIN, "web": MemberRole.AFFECTED}
        ids = _ids(session_factory)
        assert {str(i) for i in detail.impacted_ids} == {ids["app"], ids["proxy"]}


def test_unrelated_failures_are_separate_incidents(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _step(session_factory, clock, {})
    _step(session_factory, clock, {"db": Status.DOWN, "other": Status.DEGRADED})

    with session_factory() as session:
        titles = {i.title for i in queries.list_incidents(session, state=IncidentState.OPEN)}
    assert titles == {"db down", "other degraded"}


def test_incident_grows_and_resolves(session_factory: SessionFactory, clock: FixedClock) -> None:
    _step(session_factory, clock, {})
    _step(session_factory, clock, {"db": Status.DOWN})
    grown = _step(session_factory, clock, {"db": Status.DOWN, "app": Status.DOWN})
    assert EventKind.INCIDENT_UPDATED in _kinds(grown)

    resolved = _step(session_factory, clock, {})

    assert EventKind.INCIDENT_RESOLVED in _kinds(resolved)
    with session_factory() as session:
        [incident] = queries.list_incidents(session)
        assert incident.state == IncidentState.RESOLVED
        assert incident.member_count == 2
        assert incident.resolved_at is not None


def test_stale_data_does_not_open_incidents(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _step(session_factory, clock, {})
    clock.set(clock.now() + timedelta(hours=1))  # everything goes stale -> unknown

    with transaction(session_factory) as session:
        events = evaluate(session, clock.now())
        assert {e.to_status for e in events} == {Status.UNKNOWN}
        assert queries.list_incidents(session) == []


def test_events_are_listed_newest_first(session_factory: SessionFactory, clock: FixedClock) -> None:
    _step(session_factory, clock, {})
    _step(session_factory, clock, {"db": Status.DOWN})
    _step(session_factory, clock, {})

    with session_factory() as session:
        events, cursor = queries.list_events(session, limit=2)
        older, _ = queries.list_events(session, before=events[-1].id, limit=50)
    assert cursor is not None
    timeline = [e.at for e in events + older]
    assert timeline == sorted(timeline, reverse=True)
    assert len({e.id for e in events + older}) == len(events + older)


def test_earlier_failure_is_not_merged_into_a_later_outage(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _step(session_factory, clock, {})
    _step(session_factory, clock, {"proxy": Status.DEGRADED})
    _step(session_factory, clock, {"proxy": Status.DEGRADED, "db": Status.DOWN})

    # web depends on both; it must not merge the two incidents into one.
    events = _step(
        session_factory, clock, {"proxy": Status.DEGRADED, "db": Status.DOWN, "web": Status.DOWN}
    )

    assert EventKind.INCIDENT_RESOLVED not in _kinds(events)
    with session_factory() as session:
        titles = sorted(i.title for i in queries.list_incidents(session, state=IncidentState.OPEN))
    # web joins the newest explaining origin (db).
    assert titles == ["db down · 1 affected", "proxy degraded"]


def test_incident_continues_when_its_origin_recovers_first(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _step(session_factory, clock, {})
    _step(session_factory, clock, {"db": Status.DOWN, "web": Status.DOWN})

    events = _step(session_factory, clock, {"web": Status.DOWN})

    assert EventKind.INCIDENT_RESOLVED not in _kinds(events)
    with session_factory() as session:
        [incident] = queries.list_incidents(session, state=IncidentState.OPEN)
        assert incident.title == "web down"
        detail = queries.get_incident(session, incident.id)
        assert detail is not None
        status = {m.resource_name: m.status for m in detail.members}
        assert status == {"db": Status.HEALTHY, "web": Status.DOWN}  # db kept as history


def test_same_evaluation_events_keep_their_order(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _step(session_factory, clock, {})
    _step(session_factory, clock, {"db": Status.DOWN, "other": Status.DOWN})

    with session_factory() as session:
        events, _ = queries.list_events(session, limit=10)
    kinds = [e.kind for e in reversed(events)]  # oldest first
    # Status changes are recorded before the incidents they cause.
    assert kinds.index(EventKind.INCIDENT_OPENED) > max(
        i for i, k in enumerate(kinds) if k == EventKind.STATUS_CHANGED
    )


def test_old_resolved_incidents_are_pruned(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _step(session_factory, clock, {})
    for _ in range(3):
        _step(session_factory, clock, {"db": Status.DOWN})
        _step(session_factory, clock, {})

    with transaction(session_factory) as session:
        queries.prune_incidents(session, keep_resolved=1)
    with session_factory() as session:
        assert len(queries.list_incidents(session)) == 1


# --- grouping with dependency cycles (declared by hand, ADR 0016) ---


def _graph(edges: Sequence[tuple[uuid.UUID, uuid.UUID]]) -> DependencyGraph:
    out: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    into: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for a, b in edges:
        out[a].add(b)
        into[b].add(a)
    return DependencyGraph(
        depends_on={k: frozenset(v) for k, v in out.items()},
        dependents={k: frozenset(v) for k, v in into.items()},
    )


def _ids_for(*names: str) -> dict[str, uuid.UUID]:
    return {n: uuid.uuid5(uuid.NAMESPACE_DNS, n) for n in names}


def test_resources_failing_together_in_a_cycle_are_one_incident() -> None:
    ids = _ids_for("router", "nas", "photos")
    graph = _graph(
        [(ids["router"], ids["nas"]), (ids["nas"], ids["router"]), (ids["photos"], ids["nas"])]
    )
    at = datetime(2026, 1, 1, tzinfo=UTC)
    names = {v: k for k, v in ids.items()}

    groups = _assign(
        graph, dict.fromkeys(ids.values(), at), dict.fromkeys(ids.values(), Status.DOWN), names
    )

    assert {names[o]: {names[m] for m in g} for o, g in groups.items()} == {
        "nas": {"nas", "router", "photos"}
    }


def test_the_first_to_fail_in_a_cycle_is_the_origin() -> None:
    ids = _ids_for("a", "b", "c")
    graph = _graph([(ids["a"], ids["b"]), (ids["b"], ids["c"]), (ids["c"], ids["a"])])
    at = datetime(2026, 1, 1, tzinfo=UTC)
    since = {ids["a"]: at, ids["b"]: at + timedelta(seconds=5), ids["c"]: at + timedelta(seconds=9)}
    names = {v: k for k, v in ids.items()}

    groups = _assign(graph, since, dict.fromkeys(ids.values(), Status.DOWN), names)

    assert {names[o]: {names[m] for m in g} for o, g in groups.items()} == {"a": {"a", "b", "c"}}


def test_a_long_ring_opens_one_incident() -> None:
    nodes = [uuid.uuid4() for _ in range(2000)]
    graph = _graph([(n, nodes[(i + 1) % len(nodes)]) for i, n in enumerate(nodes)])
    at = datetime(2026, 1, 1, tzinfo=UTC)

    groups = _assign(graph, dict.fromkeys(nodes, at), dict.fromkeys(nodes, Status.DOWN), {})

    assert len(groups) == 1 and len(next(iter(groups.values()))) == 2000


def test_failing_dependencies_match_a_walk_of_the_graph() -> None:
    rng = random.Random(7)  # noqa: S311 - reproducible test data
    for _ in range(30):
        nodes = [uuid.uuid4() for _ in range(40)]
        edges = [(rng.choice(nodes), rng.choice(nodes)) for _ in range(rng.randint(10, 120))]
        graph = _graph([(a, b) for a, b in edges if a != b])
        failing = set(rng.sample(nodes, 15))

        reach = failing_dependencies(graph, failing)

        found = {n: reach.members(reach.masks[n]) for n in failing}
        assert found == {n: dependency_closure(graph, n) & failing for n in failing}


def test_grouping_many_failures_with_many_dependencies_is_fast() -> None:
    rng = random.Random(1)  # noqa: S311 - reproducible test data
    nodes = [uuid.uuid4() for _ in range(1000)]
    edges = [(n, rng.choice(nodes)) for n in nodes for _ in range(50)]
    graph = _graph([(a, b) for a, b in edges if a != b])
    at = datetime(2026, 1, 1, tzinfo=UTC)
    since = {n: at + timedelta(seconds=rng.randint(0, 5)) for n in nodes}

    started = time.perf_counter()
    groups = _assign(graph, since, dict.fromkeys(nodes, Status.DOWN), {})

    assert time.perf_counter() - started < 5  # was about 20 s before the cycles were condensed
    assert sum(len(g) for g in groups.values()) == 1000


OVERLAY = Overlay()


def _step_with(
    factory: SessionFactory,
    clock: FixedClock,
    statuses: dict[str, Status],
    simulated: dict[str, Status],
) -> None:
    """A sync with a rehearsal's simulated statuses laid over some resources (ADR 0028)."""
    with transaction(factory) as session:
        source = ensure_source(session, "test", "fake", clock.now())
        apply_sync(session, source, SNAPSHOT, _observe(statuses, clock.now()), clock.now())
        ids = {r.name: r.id for r in session.scalars(select(ResourceRow))}
        OVERLAY.clear()
        for name, status in simulated.items():
            OVERLAY.set(ids[name], Simulated(status, "rehearsal", clock.now() + timedelta(hours=1)))
        OVERLAY.apply(session, clock.now())
        evaluate(session, clock.now())
    clock.set(clock.now() + timedelta(seconds=10))


def _open(factory: SessionFactory) -> list[tuple[str, bool]]:
    with factory() as session:
        return [
            (i.title, i.simulated)
            for i in queries.list_incidents(session, state=IncidentState.OPEN)
        ]


def test_a_simulated_failure_never_makes_a_real_incident_look_simulated(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    """Threat model T29: a rehearsal next to a real outage leaves the outage real."""
    _step_with(session_factory, clock, {}, {})
    _step_with(session_factory, clock, {"db": Status.DOWN}, {})
    assert _open(session_factory) == [("db down", False)]
    _step_with(session_factory, clock, {"db": Status.DOWN}, {"web": Status.DEGRADED})
    assert _open(session_factory) == [("db down · 1 affected", False)]
    _step_with(session_factory, clock, {"db": Status.DOWN}, {})
    assert _open(session_factory) == [("db down", False)]


def test_a_simulated_incident_that_something_real_joins_is_real(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _step_with(session_factory, clock, {}, {})
    _step_with(session_factory, clock, {}, {"db": Status.DOWN})
    assert _open(session_factory) == [("db down", True)]
    # web really fails, explained by db: the same incident, and real from now on.
    _step_with(session_factory, clock, {"web": Status.DEGRADED}, {"db": Status.DOWN})
    assert _open(session_factory) == [("db down · 1 affected", False)]


# --- flapping (ADR 0029) ---


def test_a_failure_back_within_minutes_reopens_its_incident(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _step(session_factory, clock, {})
    for _ in range(3):  # down, up, down, up, down, up: one incident
        _step(session_factory, clock, {"db": Status.DOWN})
        events = _step(session_factory, clock, {})
        assert EventKind.INCIDENT_RESOLVED in _kinds(events)
    reopened = _step(session_factory, clock, {"db": Status.DOWN})
    assert _kinds(reopened).count(EventKind.INCIDENT_REOPENED) == 1
    assert EventKind.INCIDENT_OPENED not in _kinds(reopened)
    with session_factory() as session:
        incidents = queries.list_incidents(session, state=None)
        assert len(incidents) == 1 and incidents[0].state == IncidentState.OPEN
        detail = queries.get_incident(session, incidents[0].id)
        assert detail is not None and detail.resolved_at is None
    # Well after its end, a new failure is a new incident.
    _step(session_factory, clock, {})
    clock.set(clock.now() + timedelta(minutes=11))
    events = _step(session_factory, clock, {"db": Status.DOWN})
    assert EventKind.INCIDENT_OPENED in _kinds(events)


def test_a_resource_that_keeps_changing_is_flapping(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _step(session_factory, clock, {})
    for status in (Status.DOWN, Status.HEALTHY, Status.DOWN, Status.HEALTHY):
        _step(session_factory, clock, {"db": status})

    def flapping() -> set[str]:
        with session_factory() as session:
            return {r.name for r in get_topology(session, clock.now()).resources if r.flapping}

    assert flapping() == set()  # four changes: not yet
    _step(session_factory, clock, {"db": Status.DOWN})
    assert flapping() == {"db"}
    clock.set(clock.now() + timedelta(minutes=31))
    assert flapping() == set()


def test_a_reopened_incident_is_real_or_simulated_by_what_fails_now(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    """Review of ADR 0029: a rehearsal reopened a real incident, which then looked
    real and paged people as a real outage."""
    _step_with(session_factory, clock, {}, {})
    _step_with(session_factory, clock, {"db": Status.DOWN}, {})
    _step_with(session_factory, clock, {}, {})
    _step_with(session_factory, clock, {}, {"db": Status.DOWN})  # a rehearsal
    assert _open(session_factory) == [("db down", True)]
    _step_with(session_factory, clock, {}, {})
    _step_with(session_factory, clock, {"db": Status.DOWN}, {})  # real again
    assert _open(session_factory) == [("db down", False)]


def test_a_reopen_says_so_once_and_keeps_the_members(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _step(session_factory, clock, {})
    _step(session_factory, clock, {"db": Status.DOWN})
    _step(session_factory, clock, {})
    events = _step(session_factory, clock, {"db": Status.DOWN, "app": Status.DOWN})
    kinds = _kinds(events)
    assert kinds.count(EventKind.INCIDENT_REOPENED) == 1
    assert EventKind.INCIDENT_UPDATED not in kinds
    with session_factory() as session:
        [incident] = queries.list_incidents(session, state=IncidentState.OPEN)
        detail = queries.get_incident(session, incident.id)
        assert detail is not None
        roles = {m.resource_name: (m.role, m.status) for m in detail.members}
    assert roles == {
        "db": (MemberRole.SUSPECTED_ORIGIN, Status.DOWN),
        "app": (MemberRole.AFFECTED, Status.DOWN),
    }


def test_the_incident_of_the_same_origin_is_reopened_first(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    """Two incidents ended; the failure of db reopens db's, not the newer one that
    merely had db as a member."""
    _step(session_factory, clock, {})
    _step(session_factory, clock, {"db": Status.DOWN})  # incident A: db
    _step(session_factory, clock, {})
    _step(session_factory, clock, {"other": Status.DOWN})  # incident B: other
    _step(session_factory, clock, {})
    _step(session_factory, clock, {"db": Status.DOWN})
    with session_factory() as session:
        [open_one] = queries.list_incidents(session, state=IncidentState.OPEN)
        assert str(open_one.suspected_origin_id) == _ids(session_factory)["db"]
        assert len(queries.list_incidents(session, state=None)) == 2


def test_rehearsals_do_not_make_anything_flap(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _step_with(session_factory, clock, {}, {})
    for _ in range(3):
        _step_with(session_factory, clock, {}, {"db": Status.DOWN})
        _step_with(session_factory, clock, {}, {})
    with session_factory() as session:
        assert not any(r.flapping for r in get_topology(session, clock.now()).resources)


def test_the_details_and_the_list_mark_flapping_too(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _step(session_factory, clock, {})
    for status in (Status.DOWN, Status.HEALTHY, Status.DOWN, Status.HEALTHY, Status.DOWN):
        _step(session_factory, clock, {"db": status})
    db = uuid.UUID(_ids(session_factory)["db"])
    with session_factory() as session:
        detail = get_resource(session, db, clock.now())
        assert detail is not None and detail.flapping
        page = list_resources(session, clock.now())
        assert {r.name for r in page.items if r.flapping} == {"db"}
