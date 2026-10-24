import math
import zlib
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import ClassVar

from nexus3d.connectors.base import (
    Connector,
    InventorySnapshot,
    LogEntry,
    RelationRecord,
    ResourceRecord,
    StatusObservation,
)
from nexus3d.connectors.mock.scenario import Scenario, ScenarioFault
from nexus3d.domain import Capability, Load, Status
from nexus3d.domain.clock import Clock


class MockConnector(Connector):
    kind: ClassVar[str] = "mock"
    capabilities: ClassVar[frozenset[Capability]] = frozenset(
        {
            Capability.SYNC_RESOURCES,
            Capability.GET_STATUS,
            Capability.DISCOVER_RELATIONS,
            Capability.QUERY_LOGS,
        }
    )

    def __init__(self, scenario: Scenario, clock: Clock) -> None:
        self._scenario = scenario
        self._clock = clock
        self._faults = {f.name: f for f in scenario.faults}
        self._active: list[str] = []
        self._load: dict[str, Load] = {}

    # Fault simulation. This changes only the mock's own state, never infrastructure.

    @property
    def faults(self) -> list[ScenarioFault]:
        return list(self._faults.values())

    @property
    def active_faults(self) -> list[str]:
        return list(self._active)

    def activate(self, name: str) -> None:
        if name not in self._faults:
            raise KeyError(name)
        if name not in self._active:
            self._active.append(name)

    def deactivate(self, name: str) -> None:
        if name not in self._faults:
            raise KeyError(name)
        if name in self._active:
            self._active.remove(name)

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
        observations = {
            (r.id, signal): StatusObservation(
                external_id=r.id,
                signal=signal,
                status=s.status,
                observed_at=now - timedelta(seconds=s.age_seconds),
                ttl_seconds=s.ttl_seconds,
                detail=s.detail,
            )
            for r in self._scenario.resources
            for signal, s in r.signals.items()
        }
        for name in self._active:  # later faults win
            for f in self._faults[name].signals:
                observations[(f.resource, f.signal)] = StatusObservation(
                    external_id=f.resource,
                    signal=f.signal,
                    status=f.status,
                    observed_at=now,
                    ttl_seconds=f.ttl_seconds,
                    detail=f.detail,
                    simulated=True,
                )
        down = {o.external_id for o in observations.values() if o.status is Status.DOWN}
        self._load = {
            r.id: Load(
                at=now,
                # A slow swell, different per resource, so the demo city breathes.
                cpu=round(
                    r.load.cpu
                    * (1 + 0.2 * math.sin(now.timestamp() / 45 + zlib.crc32(r.id.encode()))),
                    3,
                ),
                cpus=r.load.cpus,
                memory=r.load.memory_mb << 20,
                memory_limit=r.load.memory_limit_mb << 20 if r.load.memory_limit_mb else None,
            )
            for r in self._scenario.resources
            if r.load is not None and r.id not in down
        }
        return list(observations.values())

    def load(self) -> Mapping[str, Load]:
        return self._load

    async def query_logs(self, external_id: str, since: datetime, limit: int) -> Sequence[LogEntry]:
        now = self._clock.now()
        entries = [
            LogEntry(
                at=now - timedelta(seconds=log.age_seconds), level=log.level, message=log.message
            )
            for r in self._scenario.resources
            if r.id == external_id
            for log in r.logs
        ]
        for name in self._active:
            entries += [
                LogEntry(
                    at=now - timedelta(seconds=log.age_seconds),
                    level=log.level,
                    message=log.message,
                    simulated=True,
                )
                for log in self._faults[name].logs
                if log.resource == external_id
            ]
        recent = sorted((e for e in entries if e.at >= since), key=lambda e: e.at)
        return recent[-limit:] if limit > 0 else []

    async def close(self) -> None:
        return None
