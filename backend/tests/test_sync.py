import asyncio
import logging
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import ClassVar

import pytest
from sqlalchemy import select

from nexus3d.connectors.base import (
    Connector,
    InventorySnapshot,
    RelationRecord,
    ResourceRecord,
    StatusObservation,
)
from nexus3d.db import SessionFactory
from nexus3d.domain import Capability, RelationType, ResourceType, Status
from nexus3d.domain.clock import FixedClock
from nexus3d.inventory import queries
from nexus3d.inventory.models import RelationRow, ResourceRow, SourceRow
from nexus3d.sources import ConfiguredSource, retire_unconfigured, sync_source


class FakeConnector(Connector):
    kind: ClassVar[str] = "fake"
    capabilities: ClassVar[frozenset[Capability]] = frozenset(
        {Capability.SYNC_RESOURCES, Capability.GET_STATUS}
    )

    def __init__(self, clock: FixedClock) -> None:
        self.clock = clock
        self.resources = ["host", "app"]
        self.fail: Exception | None = None
        self.observed_offset = timedelta(0)
        self.signals = ["availability"]
        self.delay = 0.0

    async def sync_resources(self) -> InventorySnapshot:
        if self.fail:
            raise self.fail
        if self.delay:
            await asyncio.sleep(self.delay)
        return InventorySnapshot(
            resources=[
                ResourceRecord(external_id=r, type=ResourceType.CONTAINER, name=r)
                for r in self.resources
            ],
            relations=[
                RelationRecord(
                    from_external_id="app", to_external_id="host", type=RelationType.RUNS_ON
                ),
                RelationRecord(
                    from_external_id="app", to_external_id="ghost", type=RelationType.RUNS_ON
                ),
            ],
        )

    async def get_status(self) -> Sequence[StatusObservation]:
        return [
            StatusObservation(
                external_id=r,
                signal=signal,
                status=Status.HEALTHY,
                observed_at=self.clock.now() + self.observed_offset,
                ttl_seconds=60,
            )
            for r in [*self.resources, "ghost"]
            for signal in self.signals
        ]

    async def close(self) -> None:
        return None


def _sync(
    source: ConfiguredSource, factory: SessionFactory, clock: FixedClock, time_limit: float = 5
) -> None:
    asyncio.run(sync_source(source, factory, clock, time_limit=time_limit))


def _source_error(factory: SessionFactory) -> str | None:
    with factory() as session:
        row = session.scalar(select(SourceRow))
        assert row is not None
        error: str | None = row.last_sync_error
        return error


def _ids(factory: SessionFactory) -> dict[str, str]:
    with factory() as session:
        return {r.external_id: str(r.id) for r in session.scalars(select(ResourceRow))}


def test_resource_ids_are_stable_across_syncs(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    source = ConfiguredSource("fake", FakeConnector(clock))

    _sync(source, session_factory, clock)
    first = _ids(session_factory)
    clock.set(clock.now() + timedelta(seconds=30))
    _sync(source, session_factory, clock)

    assert _ids(session_factory) == first


def test_relations_and_observations_for_unknown_resources_are_skipped(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _sync(ConfiguredSource("fake", FakeConnector(clock)), session_factory, clock)

    with session_factory() as session:
        assert len(list(session.scalars(select(RelationRow)))) == 1


def test_missing_resource_is_marked_removed_with_its_relations(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    connector = FakeConnector(clock)
    source = ConfiguredSource("fake", connector)
    _sync(source, session_factory, clock)

    connector.resources = ["host"]
    _sync(source, session_factory, clock)

    with session_factory() as session:
        app = session.scalar(select(ResourceRow).where(ResourceRow.external_id == "app"))
        assert app is not None and app.removed_at is not None
        assert list(session.scalars(select(RelationRow))) == []
        page = queries.list_resources(session, clock.now())
        assert [r.external_id for r in page.items] == ["host"]


def test_failed_sync_keeps_data_and_status_goes_stale(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    connector = FakeConnector(clock)
    source = ConfiguredSource("fake", connector)
    _sync(source, session_factory, clock)

    connector.fail = ConnectionError("unreachable")
    clock.set(clock.now() + timedelta(seconds=120))
    _sync(source, session_factory, clock)

    with session_factory() as session:
        row = session.scalar(select(SourceRow))
        assert row is not None
        assert row.last_sync_error == "unreachable"
        page = queries.list_resources(session, clock.now())
        assert len(page.items) == 2
        assert all(r.status == Status.UNKNOWN and r.stale for r in page.items)


def test_sync_error_exposes_only_a_code(session_factory: SessionFactory, clock: FixedClock) -> None:
    connector = FakeConnector(clock)
    connector.fail = ConnectionError("https://admin:hunter2@192.0.2.1/api refused")

    _sync(ConfiguredSource("fake", connector), session_factory, clock)

    assert _source_error(session_factory) == "unreachable"


def test_invalid_connector_output_is_rejected_without_partial_writes(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    connector = FakeConnector(clock)
    connector.resources = ["host", "host"]

    _sync(ConfiguredSource("fake", connector), session_factory, clock)

    assert _source_error(session_factory) == "invalid_data"
    assert _ids(session_factory) == {}


def test_naive_observation_time_is_rejected(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    class NaiveClock(FixedClock):
        def now(self) -> datetime:
            return super().now().replace(tzinfo=None)

    connector = FakeConnector(NaiveClock(clock.now()))

    _sync(ConfiguredSource("fake", connector), session_factory, clock)

    assert _source_error(session_factory) == "invalid_data"


def test_slow_connector_times_out(session_factory: SessionFactory, clock: FixedClock) -> None:
    connector = FakeConnector(clock)
    connector.delay = 1

    _sync(ConfiguredSource("fake", connector), session_factory, clock, time_limit=0.05)

    assert _source_error(session_factory) == "timeout"


def test_connector_without_status_capability_still_syncs_resources(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    class InventoryOnly(FakeConnector):
        capabilities: ClassVar[frozenset[Capability]] = frozenset({Capability.SYNC_RESOURCES})

        async def get_status(self) -> Sequence[StatusObservation]:
            raise AssertionError("must not be called")

    _sync(ConfiguredSource("fake", InventoryOnly(clock)), session_factory, clock)

    assert _source_error(session_factory) is None
    assert set(_ids(session_factory)) == {"host", "app"}


def test_observation_from_the_future_does_not_extend_freshness(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    connector = FakeConnector(clock)
    connector.observed_offset = timedelta(days=1)
    _sync(ConfiguredSource("fake", connector), session_factory, clock)

    clock.set(clock.now() + timedelta(seconds=61))

    with session_factory() as session:
        page = queries.list_resources(session, clock.now())
        assert all(r.status == Status.UNKNOWN and r.stale for r in page.items)


def test_signal_no_longer_reported_is_dropped(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    connector = FakeConnector(clock)
    connector.signals = ["availability", "latency"]
    source = ConfiguredSource("fake", connector)
    _sync(source, session_factory, clock)

    connector.signals = ["availability"]
    _sync(source, session_factory, clock)

    with session_factory() as session:
        app = session.scalar(select(ResourceRow).where(ResourceRow.external_id == "app"))
        assert app is not None
        detail = queries.get_resource(session, app.id, clock.now())
        assert detail is not None
        assert [s.signal for s in detail.signals] == ["availability"]
        assert detail.status == Status.HEALTHY


def test_resources_of_unconfigured_sources_are_retired(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _sync(ConfiguredSource("old", FakeConnector(clock)), session_factory, clock)

    retire_unconfigured([], session_factory, clock)

    with session_factory() as session:
        assert queries.list_resources(session, clock.now()).items == []


def test_a_new_source_is_listed_before_its_first_sync(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    """Applying the settings registers new sources at once: the console can address a
    source it just created even while its first sync still runs (it once flaked)."""
    retire_unconfigured([ConfiguredSource("fresh", FakeConnector(clock))], session_factory, clock)

    with session_factory() as session:
        row = session.scalar(select(SourceRow).where(SourceRow.name == "fresh"))
        assert row is not None and row.last_sync_at is None


def test_an_edge_reported_by_a_connector_replaces_the_declared_one(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    """A source name reused for another kind, with the same ids: the connector's edge
    must not collide with the one declared before (it once failed the sync)."""
    from nexus3d.db import transaction
    from nexus3d.inventory.sync import (
        DeclaredRelation,
        apply_declared_relations,
        apply_sync,
        ensure_source,
    )

    records = [ResourceRecord(n, ResourceType.SERVICE, n) for n in ("x", "y")]
    declared = [DeclaredRelation("lab", "x", "lab", "y")]
    with transaction(session_factory) as session:
        source = ensure_source(session, "lab", "manual", clock.now())
        apply_sync(session, source, InventorySnapshot(records, []), None, clock.now())
        assert apply_declared_relations(session, declared) == 1
    with transaction(session_factory) as session:
        source = ensure_source(session, "lab", "probe", clock.now())
        reported = [RelationRecord("x", "y", RelationType.DEPENDS_ON)]
        apply_sync(session, source, InventorySnapshot(records, reported), None, clock.now())
        apply_declared_relations(session, [])
    with session_factory() as session:
        [edge] = session.scalars(select(RelationRow)).all()
        assert edge.origin.value == "discovered"


def test_an_expected_failure_is_one_line_without_secrets(
    session_factory: SessionFactory, clock: FixedClock, caplog: pytest.LogCaptureFixture
) -> None:
    connector = FakeConnector(clock)
    connector.fail = ConnectionError("http://user:secret@192.0.2.9:2375 refused")
    with caplog.at_level(logging.INFO, logger="nexus3d.sources"):
        _sync(ConfiguredSource("docker-1", connector), session_factory, clock)
    (record,) = [r for r in caplog.records if "failed" in r.getMessage()]
    assert record.levelno == logging.WARNING and record.exc_info is None
    assert record.getMessage() == "sync of source docker-1 failed (unreachable: ConnectionError)"
    assert "secret" not in caplog.text


def test_an_unexpected_failure_keeps_its_traceback(
    session_factory: SessionFactory, clock: FixedClock, caplog: pytest.LogCaptureFixture
) -> None:
    connector = FakeConnector(clock)
    connector.fail = KeyError("bug")
    with caplog.at_level(logging.INFO, logger="nexus3d.sources"):
        _sync(ConfiguredSource("docker-1", connector), session_factory, clock)
    (record,) = [r for r in caplog.records if "failed" in r.getMessage()]
    assert record.levelno == logging.ERROR and record.exc_info is not None
