from collections.abc import Sequence
from datetime import timedelta
from typing import ClassVar

from nexus3d.connectors.base import (
    Connector,
    InventorySnapshot,
    RelationRecord,
    ResourceRecord,
    StatusObservation,
)
from nexus3d.connectors.mock.scenario import Scenario
from nexus3d.domain import Capability
from nexus3d.domain.clock import Clock


class MockConnector(Connector):
    kind: ClassVar[str] = "mock"
    capabilities: ClassVar[frozenset[Capability]] = frozenset(
        {Capability.SYNC_RESOURCES, Capability.GET_STATUS, Capability.DISCOVER_RELATIONS}
    )

    def __init__(self, scenario: Scenario, clock: Clock) -> None:
        self._scenario = scenario
        self._clock = clock

    async def sync_resources(self) -> InventorySnapshot:
        return InventorySnapshot(
            resources=[
                ResourceRecord(
                    external_id=r.id,
                    type=r.type,
                    name=r.name,
                    zone=r.zone,
                    attributes=dict(r.attributes),
                )
                for r in self._scenario.resources
            ],
            relations=[
                RelationRecord(from_external_id=rel.from_, to_external_id=rel.to, type=rel.type)
                for rel in self._scenario.relations
            ],
        )

    async def get_status(self) -> Sequence[StatusObservation]:
        now = self._clock.now()
        return [
            StatusObservation(
                external_id=r.id,
                signal=signal,
                status=s.status,
                observed_at=now - timedelta(seconds=s.age_seconds),
                ttl_seconds=s.ttl_seconds,
                detail=s.detail,
            )
            for r in self._scenario.resources
            for signal, s in r.signals.items()
        ]

    async def close(self) -> None:
        return None
