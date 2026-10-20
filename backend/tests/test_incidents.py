from collections.abc import Sequence
from datetime import datetime, timedelta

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
from nexus3d.incidents.detection import evaluate
from nexus3d.incidents.models import EventRow
from nexus3d.inventory.models import ResourceRow
from nexus3d.inventory.sync import apply_sync, ensure_source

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
