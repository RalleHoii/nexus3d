import asyncio
from collections.abc import Sequence
from datetime import timedelta
from typing import ClassVar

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
from nexus3d.sources import ConfiguredSource, sync_source


class FakeConnector(Connector):
    kind: ClassVar[str] = "fake"
    capabilities: ClassVar[frozenset[Capability]] = frozenset({Capability.SYNC_RESOURCES})

    def __init__(self, clock: FixedClock) -> None:
        self.clock = clock
        self.resources = ["host", "app"]
        self.fail = False

    async def sync_resources(self) -> InventorySnapshot:
        if self.fail:
            raise ConnectionError("unreachable")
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
                signal="availability",
                status=Status.HEALTHY,
                observed_at=self.clock.now(),
                ttl_seconds=60,
            )
            for r in [*self.resources, "ghost"]
        ]

    async def close(self) -> None:
        return None


def _sync(source: ConfiguredSource, factory: SessionFactory, clock: FixedClock) -> None:
    asyncio.run(sync_source(source, factory, clock))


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

    connector.fail = True
    clock.set(clock.now() + timedelta(seconds=120))
    _sync(source, session_factory, clock)

    with session_factory() as session:
        row = session.scalar(select(SourceRow))
        assert row is not None
        assert row.last_sync_error == "ConnectionError: unreachable"
        page = queries.list_resources(session, clock.now())
        assert len(page.items) == 2
        assert all(r.status == Status.UNKNOWN and r.stale for r in page.items)
