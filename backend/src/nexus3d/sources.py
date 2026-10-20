"""Composition root for infrastructure sources: builds connectors from settings
and keeps the inventory in sync with them."""

import asyncio
import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import select

from nexus3d.connectors.base import CapabilityNotSupportedError, Connector
from nexus3d.connectors.mock import MockConnector, load_scenario
from nexus3d.db import SessionFactory, transaction
from nexus3d.domain import Capability, EventKind, SyncErrorCode
from nexus3d.domain.clock import Clock
from nexus3d.incidents.broadcast import Broadcaster
from nexus3d.incidents.detection import evaluate
from nexus3d.incidents.models import EventRow
from nexus3d.incidents.queries import event_views, prune_events
from nexus3d.incidents.views import EventView
from nexus3d.inventory.sync import (
    InvalidConnectorDataError,
    apply_sync,
    ensure_source,
    record_sync_failure,
    retire_unconfigured_sources,
)
from nexus3d.settings import Settings
from nexus3d.simulation import FaultView, SimulationController, SimulationView, UnknownFaultError

log = logging.getLogger(__name__)

SYNC_TIMEOUT_SECONDS = 60.0
EVENT_RETENTION = 5000


@dataclass(frozen=True, slots=True)
class ConfiguredSource:
    name: str
    connector: Connector


def build_sources(settings: Settings, clock: Clock) -> list[ConfiguredSource]:
    sources: list[ConfiguredSource] = []
    if settings.demo:
        scenario = load_scenario(settings.demo_scenario)
        sources.append(ConfiguredSource(name="demo", connector=MockConnector(scenario, clock)))
    return sources


def classify_error(exc: BaseException) -> SyncErrorCode:
    match exc:
        case TimeoutError():
            return SyncErrorCode.TIMEOUT
        case PermissionError():
            return SyncErrorCode.AUTH
        case ConnectionError() | OSError():
            return SyncErrorCode.UNREACHABLE
        case CapabilityNotSupportedError():
            return SyncErrorCode.UNSUPPORTED
        case InvalidConnectorDataError():
            return SyncErrorCode.INVALID_DATA
        case _:
            return SyncErrorCode.INTERNAL


async def sync_source(
    source: ConfiguredSource,
    factory: SessionFactory,
    clock: Clock,
    time_limit: float = SYNC_TIMEOUT_SECONDS,
) -> list[uuid.UUID]:
    """Sync one source. Never raises: failures are logged and recorded on the source.
    Returns the ids of events created (sync failed / recovered)."""
    connector = source.connector
    capabilities = connector.capabilities

    def _apply() -> list[uuid.UUID]:
        with transaction(factory) as session:
            now = clock.now()
            row = ensure_source(session, source.name, connector.kind, now)
            recovered = row.last_sync_error is not None
            result = apply_sync(session, row, snapshot, observations, now)
            log.info("synced source %s: %s", source.name, result)
            if not recovered:
                return []
            event = EventRow(at=now, kind=EventKind.SYNC_RECOVERED, detail=source.name)
            session.add(event)
            session.flush()
            return [event.id]

    def _fail(code: SyncErrorCode) -> list[uuid.UUID]:
        with transaction(factory) as session:
            now = clock.now()
            row = ensure_source(session, source.name, connector.kind, now)
            first_failure = row.last_sync_error is None
            record_sync_failure(row, code)
            if not first_failure:
                return []
            event = EventRow(
                at=now, kind=EventKind.SYNC_FAILED, detail=f"{source.name}: {code.value}"
            )
            session.add(event)
            session.flush()
            return [event.id]

    try:
        async with asyncio.timeout(time_limit):
            snapshot = (
                await connector.sync_resources()
                if Capability.SYNC_RESOURCES in capabilities
                else None
            )
            observations = (
                await connector.get_status() if Capability.GET_STATUS in capabilities else None
            )
        return await asyncio.to_thread(_apply)  # rolled back as a whole on error
    except Exception as exc:  # a failing source must not stop the others
        code = classify_error(exc)
        log.exception("sync of source %s failed (%s)", source.name, code.value)
        try:
            return await asyncio.to_thread(_fail, code)
        except Exception:
            log.exception("could not record sync failure of source %s", source.name)
            return []


def retire_unconfigured(
    sources: list[ConfiguredSource], factory: SessionFactory, clock: Clock
) -> None:
    with transaction(factory) as session:
        retire_unconfigured_sources(session, [s.name for s in sources], clock.now())


@dataclass(frozen=True, slots=True)
class Note:
    """An event recorded together with the next evaluation (e.g. simulation start)."""

    kind: EventKind
    detail: str


class Runtime:
    """Keeps the inventory and incidents current and publishes new events.

    Refreshes are serialised: the periodic loop and simulation changes never
    interleave.
    """

    def __init__(
        self,
        sources: list[ConfiguredSource],
        factory: SessionFactory,
        clock: Clock,
        broadcaster: Broadcaster,
        event_retention: int = EVENT_RETENTION,
    ) -> None:
        self.sources = sources
        self.factory = factory
        self.clock = clock
        self.broadcaster = broadcaster
        self.event_retention = event_retention
        self._lock = asyncio.Lock()

    def simulating(self) -> bool:
        return any(
            isinstance(s.connector, MockConnector) and s.connector.active_faults
            for s in self.sources
        )

    async def refresh(self, note: Note | None = None) -> None:
        """Sync all sources, evaluate incidents, publish events. Never raises."""
        async with self._lock:
            ids: list[uuid.UUID] = []
            for source in self.sources:
                ids += await sync_source(source, self.factory, self.clock)
            try:
                ids += await asyncio.to_thread(self._evaluate, note)
                views = await asyncio.to_thread(self._load, ids)
            except Exception:
                log.exception("incident evaluation failed")
                return
            if views:
                self.broadcaster.publish(views)

    def _evaluate(self, note: Note | None) -> list[uuid.UUID]:
        simulated = self.simulating()
        with transaction(self.factory) as session:
            now = self.clock.now()
            created = []
            if note is not None:
                event = EventRow(at=now, kind=note.kind, detail=note.detail, simulated=True)
                session.add(event)
                created.append(event)
            created += evaluate(session, now, simulated=simulated)
            session.flush()
            prune_events(session, self.event_retention)
            return [e.id for e in created]

    def _load(self, ids: list[uuid.UUID]) -> list[EventView]:
        if not ids:
            return []
        with self.factory() as session:
            rows = list(
                session.scalars(select(EventRow).where(EventRow.id.in_(ids)).order_by(EventRow.at))
            )
            order = {event_id: i for i, event_id in enumerate(ids)}
            rows.sort(key=lambda r: order[r.id])
            return event_views(session, rows)

    async def run_forever(self, interval: float) -> None:
        while True:
            await asyncio.sleep(interval)
            await self.refresh()


class MockSimulation:
    """SimulationController for a mock source: toggles its faults and refreshes."""

    def __init__(
        self, source: ConfiguredSource, connector: MockConnector, runtime: Runtime
    ) -> None:
        self._source = source
        self._connector = connector
        self._runtime = runtime

    def view(self) -> SimulationView:
        active = set(self._connector.active_faults)
        return SimulationView(
            source=self._source.name,
            faults=[
                FaultView(
                    name=f.name, title=f.title, description=f.description, active=f.name in active
                )
                for f in self._connector.faults
            ],
        )

    def _title(self, name: str) -> str:
        for fault in self._connector.faults:
            if fault.name == name:
                return fault.title
        raise UnknownFaultError(name)

    async def activate(self, name: str) -> SimulationView:
        title = self._title(name)
        if name not in self._connector.active_faults:
            self._connector.activate(name)
            await self._runtime.refresh(Note(EventKind.SIMULATION_STARTED, title))
        return self.view()

    async def deactivate(self, name: str) -> SimulationView:
        title = self._title(name)
        if name in self._connector.active_faults:
            self._connector.deactivate(name)
            await self._runtime.refresh(Note(EventKind.SIMULATION_STOPPED, title))
        return self.view()

    async def clear(self) -> SimulationView:
        for name in self._connector.active_faults:
            await self.deactivate(name)
        return self.view()


def build_simulation(settings: Settings, runtime: Runtime) -> SimulationController | None:
    """Simulation is offered only for the bundled mock source, never for real sources."""
    if not settings.simulation:
        return None
    for source in runtime.sources:
        if isinstance(source.connector, MockConnector) and source.connector.faults:
            return MockSimulation(source, source.connector, runtime)
    return None
