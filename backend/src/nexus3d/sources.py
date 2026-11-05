"""Composition root for infrastructure sources: builds connectors from settings
and keeps the inventory in sync with them."""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime

import httpx2
from sqlalchemy import select

from nexus3d.agents.hub import AgentHub
from nexus3d.config import (
    AgentSourceConfig,
    DockerSourceConfig,
    ManualSourceConfig,
    ProbeSourceConfig,
    ProxmoxSourceConfig,
    SourceConfig,
    load_config,
)
from nexus3d.connectors.agent import AgentConnector
from nexus3d.connectors.base import (
    CapabilityNotSupportedError,
    Connector,
    ConnectorDataError,
)
from nexus3d.connectors.discovery import Neighbourhood
from nexus3d.connectors.docker import HOST_ID, DockerConnector
from nexus3d.connectors.manual import ManualCheck, ManualConnector, ManualEntry
from nexus3d.connectors.mock import MockConnector, load_scenario
from nexus3d.connectors.probe import ProbeConnector, ProbeEndpoint
from nexus3d.connectors.proxmox import ProxmoxConnector
from nexus3d.connectors.tls import tls_failure
from nexus3d.db import SessionFactory, transaction
from nexus3d.domain import Capability, CheckRecord, EventKind, Load, RelationType, SyncErrorCode
from nexus3d.domain.clock import Clock
from nexus3d.domain.egress import EgressGuard
from nexus3d.history.queries import record_load
from nexus3d.incidents.broadcast import Broadcaster
from nexus3d.incidents.detection import evaluate, track_observer
from nexus3d.incidents.models import EventRow
from nexus3d.incidents.queries import event_views, prune_events, prune_incidents
from nexus3d.incidents.views import EventView
from nexus3d.inventory.models import ResourceRow, SourceRow
from nexus3d.inventory.sync import (
    DeclaredRelation,
    InvalidConnectorDataError,
    apply_declared_relations,
    apply_sync,
    ensure_source,
    record_sync_failure,
    retire_unconfigured_sources,
)
from nexus3d.observer import RoundOutcome, SelfTest, assess_round, mask_round, self_test
from nexus3d.rehearsal.overlay import Overlay
from nexus3d.settings import Settings
from nexus3d.simulation import (
    FaultView,
    SimulationController,
    SimulationFailedError,
    SimulationView,
    UnknownFaultError,
)
from nexus3d.tools.gateway import LiveSignal, LogLine

log = logging.getLogger(__name__)

SYNC_TIMEOUT_SECONDS = 60.0
EVENT_RETENTION = 5000
RESOLVED_INCIDENT_RETENTION = 500


@dataclass(frozen=True, slots=True)
class ConfiguredSource:
    name: str
    connector: Connector


def demo_source(settings: Settings, clock: Clock) -> ConfiguredSource:
    scenario = load_scenario(settings.demo_scenario)
    return ConfiguredSource(name="demo", connector=MockConnector(scenario, clock))


def file_sources(settings: Settings) -> list[SourceConfig]:
    """Sources declared in ``nexus.yaml`` (``NEXUS3D_CONFIG``)."""
    if settings.config is None:
        return []
    sources = list(load_config(settings.config).sources)
    if proxmox := [s.name for s in sources if isinstance(s, ProxmoxSourceConfig)]:
        # Its token is entered and kept in the console, bound to its configuration.
        raise ValueError(
            f"{settings.config}: Proxmox sources are added in the console "
            f"(Settings → Proxmox), not in this file: {', '.join(proxmox)}"
        )
    return sources


def source_ttl(settings: Settings) -> int:
    # Fresh observations every sync; a few missed syncs count as stale.
    return max(60, settings.sync_interval_seconds * 4)


def build_sources(
    settings: Settings, clock: Clock, agents: AgentHub | None = None
) -> list[ConfiguredSource]:
    """The sources of the environment and ``nexus.yaml`` alone (no console settings)."""
    sources = [demo_source(settings, clock)] if settings.demo else []
    ttl = source_ttl(settings)
    for source in with_default_zones(file_sources(settings)):
        sources.append(ConfiguredSource(source.name, build_connector(source, clock, ttl, agents)))
    return sources


def build_connector(
    source: SourceConfig,
    clock: Clock,
    ttl: int,
    agents: AgentHub | None = None,
    neighbourhood: Neighbourhood | None = None,
    secret: str | None = None,
    guard: EgressGuard | None = None,
) -> Connector:
    """``secret``: the source's token secret, for sources that use one (ADR 0031).
    ``guard``: where the checks of websites and of resources by hand may connect."""
    if isinstance(source, ProbeSourceConfig):
        endpoints = [
            ProbeEndpoint(
                name=e.name,
                url=e.url,
                zone=e.zone or source.zone,
                expect_status=tuple(e.expect_status),
                tags=tuple(e.tags),
                confirm_after=e.confirm_after,
            )
            for e in source.endpoints
        ]
        return ProbeConnector(
            endpoints, clock, ttl_seconds=ttl, confirm_after=source.confirm_after, guard=guard
        )
    if isinstance(source, ManualSourceConfig):
        entries = [
            ManualEntry(
                name=r.name,
                type=r.type,
                zone=r.zone or source.zone,
                attributes=dict(r.attributes),
                check=None
                if r.check is None
                else ManualCheck(
                    kind=r.check.kind,
                    url=getattr(r.check, "url", ""),
                    expect_status=tuple(getattr(r.check, "expect_status", ())),
                    host=getattr(r.check, "host", ""),
                    port=getattr(r.check, "port", 0),
                ),
                tags=tuple(r.tags),
            )
            for r in source.resources
        ]
        return ManualConnector(
            entries, clock, ttl_seconds=ttl, confirm_after=source.confirm_after, guard=guard
        )
    if isinstance(source, AgentSourceConfig):
        if agents is None:
            raise ValueError("agent sources need the agent hub")
        hub, name = agents, source.name
        return AgentConnector(
            name,
            clock,
            hub.transport(name),
            neighbourhood=neighbourhood or Neighbourhood(),
            offers=lambda op: hub.offers(name, op),
            discovery=source.discovery,
            excluded=source.excluded,
            zone=source.zone,
            ttl_seconds=ttl,
        )
    if isinstance(source, ProxmoxSourceConfig):
        return ProxmoxConnector(
            source.url,
            source.token_id,
            secret,
            clock,
            zone=source.zone,
            ca=source.ca,
            ttl_seconds=ttl,
        )
    return DockerConnector(source.url, clock, zone=source.zone, ttl_seconds=ttl)


_ZONED_BY_DEFAULT = (DockerSourceConfig, AgentSourceConfig, ProxmoxSourceConfig, ProbeSourceConfig)


def with_default_zones(sources: Sequence[SourceConfig]) -> list[SourceConfig]:
    """The sources with the zone their resources get when none is set: a Docker host that
    runs on a guest of another source, that guest's source's zone; otherwise the
    source's own name (homelab feedback: every district was called "no zone"). An
    explicit zone is never replaced; manual sources keep their own per resource."""
    by_name = {s.name: s for s in sources}

    def zone_of(source: SourceConfig, seen: frozenset[str]) -> str | None:
        if source.zone or not isinstance(source, _ZONED_BY_DEFAULT):
            return source.zone
        guest = getattr(source, "runs_on", None)
        host = by_name.get(guest.split("/", 1)[0]) if guest else None
        if host is not None and host.name not in seen:
            return zone_of(host, seen | {source.name}) or host.name
        return source.name

    return [
        s
        if s.zone or not isinstance(s, _ZONED_BY_DEFAULT)
        else s.model_copy(update={"zone": zone_of(s, frozenset())})
        for s in sources
    ]


def declared_relations(sources: Sequence[SourceConfig]) -> list[DeclaredRelation]:
    """Relations declared by hand (ADR 0016, ADR 0017): ``name`` in the same source,
    or ``<source>/<external id>`` in another one."""
    declared: list[DeclaredRelation] = []
    for source in sources:
        guest = getattr(source, "runs_on", None)
        if isinstance(source, (DockerSourceConfig, AgentSourceConfig)) and guest:
            # The Docker host is that guest of another source (ADR 0017 addendum).
            to_source, _, to_id = guest.partition("/")
            declared.append(
                DeclaredRelation(
                    source.name,
                    HOST_ID,
                    to_source,
                    to_id,
                    RelationType.RUNS_ON,
                    merge=source.merged,
                )
            )
        if not isinstance(source, ManualSourceConfig):
            continue
        for r in source.resources:
            for kind, ref in r.relations():
                to_source, _, to_id = ref.partition("/") if "/" in ref else (source.name, "", ref)
                declared.append(DeclaredRelation(source.name, r.name, to_source, to_id, kind))
    return declared


def classify_error(exc: BaseException) -> SyncErrorCode:
    if tls_failure(exc) is not None:  # before "unreachable": the server answered
        return SyncErrorCode.TLS
    match exc:
        case httpx2.HTTPStatusError() if exc.response.status_code in (401, 403):
            return SyncErrorCode.AUTH
        case httpx2.TimeoutException():
            return SyncErrorCode.TIMEOUT
        case httpx2.NetworkError() | httpx2.HTTPStatusError():
            return SyncErrorCode.UNREACHABLE
        case TimeoutError():
            return SyncErrorCode.TIMEOUT
        case PermissionError():
            return SyncErrorCode.AUTH
        case ConnectionError() | OSError():
            return SyncErrorCode.UNREACHABLE
        case CapabilityNotSupportedError():
            return SyncErrorCode.UNSUPPORTED
        case InvalidConnectorDataError() | ConnectorDataError():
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

    def _fail(code: SyncErrorCode, detail: str | None = None) -> list[uuid.UUID]:
        with transaction(factory) as session:
            now = clock.now()
            row = ensure_source(session, source.name, connector.kind, now)
            first_failure = row.last_sync_error is None
            record_sync_failure(row, code, detail)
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
        created = await asyncio.to_thread(_apply)  # rolled back as a whole on error
        connector.measure_later()  # in the background, after the status
        return created
    except Exception as exc:  # a failing source must not stop the others
        connector.measure_later()  # what could not be read shows no load either
        code = classify_error(exc)
        detail = tls_failure(exc) if code is SyncErrorCode.TLS else None
        if code in (SyncErrorCode.INTERNAL, SyncErrorCode.INVALID_DATA):
            log.exception("sync of source %s failed (%s)", source.name, code.value)
        else:
            # Expected (down, slow, no agent yet): one line, no traceback. The message
            # is left out: it may carry addresses or credentials.
            log.warning(
                "sync of source %s failed (%s: %s)", source.name, code.value, type(exc).__name__
            )
        try:
            return await asyncio.to_thread(_fail, code, detail)
        except Exception:
            log.exception("could not record sync failure of source %s", source.name)
            return []


def retire_unconfigured(
    sources: list[ConfiguredSource], factory: SessionFactory, clock: Clock
) -> None:
    """Retire what is no longer configured and register what is new, so a new source is
    listed (as never synced) before its first sync finishes."""
    with transaction(factory) as session:
        now = clock.now()
        retire_unconfigured_sources(session, [s.name for s in sources], now)
        for source in sources:
            ensure_source(session, source.name, source.connector.kind, now)


@dataclass(frozen=True, slots=True)
class Round:
    """A round of reading every source, for the evaluation after it."""

    started: datetime
    outage: list[str] | None
    """The self-test's reasons when Nexus3d itself was cut off (ADR 0029 addendum)."""


@dataclass(frozen=True, slots=True)
class Note:
    """An event recorded together with the next evaluation (e.g. simulation start)."""

    kind: EventKind
    detail: str


class Runtime:
    """Keeps the inventory and incidents current and publishes new events.

    Refreshes are serialised: the periodic loop and simulation changes never
    interleave, and a simulation change is applied inside the same critical
    section as the refresh that reflects it.
    """

    def __init__(
        self,
        sources: list[ConfiguredSource],
        factory: SessionFactory,
        clock: Clock,
        broadcaster: Broadcaster,
        event_retention: int = EVENT_RETENTION,
        resolved_incident_retention: int = RESOLVED_INCIDENT_RETENTION,
    ) -> None:
        self.sources = sources
        self.factory = factory
        self.clock = clock
        self.broadcaster = broadcaster
        self.event_retention = event_retention
        self.resolved_incident_retention = resolved_incident_retention
        self.declared: list[DeclaredRelation] = []
        """Relations declared by hand; applied after every sync."""
        self.overlay = Overlay()
        """Simulated statuses of a rehearsal (ADR 0028), written before each evaluation."""
        self._load_recorded: dict[uuid.UUID, datetime] = {}
        """The time of the last reading written per resource (ADR 0030)."""
        self.listeners: list[Callable[[], None]] = []
        """Told after every refresh (e.g. the alerts, to evaluate at once)."""
        self._lock = asyncio.Lock()
        self.started_at = clock.now()
        self.last_round_at: datetime | None = None
        """When the last refresh finished reading every source."""
        self.last_progress_at: datetime | None = None
        """When the loop last finished reading a source (a long round still moves)."""
        self.self_test: Callable[[tuple[str, ...], tuple[str, int] | None], Awaitable[SelfTest]] = (
            self_test
        )
        """Whether the observer itself is cut off (ADR 0029 addendum); tests replace it."""
        self.self_test_target: tuple[str, int] | None = None
        """A host and port the self-test also tries (``NEXUS3D_SELF_TEST_TARGET``)."""

    def round_age(self) -> float:
        """Seconds without progress: since a source was last read, or a round ended
        (or since the start, before either)."""
        last = max(
            (t for t in (self.last_round_at, self.last_progress_at) if t is not None),
            default=self.started_at,
        )
        return (self.clock.now() - last).total_seconds()

    async def refresh(
        self, note: Note | None = None, change: Callable[[], None] | None = None
    ) -> bool:
        """Apply ``change`` (if any), sync all sources, evaluate incidents and publish
        events. Never raises; returns False if the evaluation failed. Events created
        before a failure are still published."""
        async with self._lock:
            if change is not None:
                change()
            ids: list[uuid.UUID] = []
            started = self.clock.now()
            for source in list(self.sources):
                ids += await sync_source(source, self.factory, self.clock)
                self.last_progress_at = self.clock.now()
            self.last_round_at = self.clock.now()
            outage = await self._cut_off(started)
            return await self._settle(ids, note, Round(started, outage))

    async def _cut_off(self, started: datetime) -> list[str] | None:
        """The self-test's reasons if Nexus3d itself is cut off in the round that began
        at ``started``: most outside checks and a local source failed, and the
        self-test failed too. None otherwise, also when it cannot tell."""
        try:
            outcome = await asyncio.to_thread(self._assess, started)
            if not outcome.suspicious:
                return None
            result = await self.self_test(outcome.hostnames, self.self_test_target)
        except Exception:
            log.exception("the self-test failed")
            return None
        if not result.failed:
            log.info("most checks failed, but the self-test passed: a real outage")
            return None
        log.warning("Nexus3d cannot reach its targets: %s", ", ".join(result.reasons()))
        return result.reasons()

    def _assess(self, started: datetime) -> RoundOutcome:
        with self.factory() as session:
            return assess_round(session, started)

    async def reevaluate(self, kind: EventKind | None = None, detail: str = "") -> bool:
        """Evaluate incidents with the overlay as it is now, without reading the sources
        again (a rehearsal's step); records an event of ``kind`` if given. A caller
        cancelled meanwhile (Stop, a closed request) does not cut it short: the lock is
        held until the evaluation in its thread is done."""
        return await asyncio.shield(self._reevaluate(kind, detail))

    async def _reevaluate(self, kind: EventKind | None, detail: str) -> bool:
        async with self._lock:
            note = Note(kind, detail) if kind is not None else None
            return await self._settle([], note)

    async def _settle(
        self, ids: list[uuid.UUID], note: Note | None, round_: Round | None = None
    ) -> bool:
        ok = True
        try:
            ids += await asyncio.to_thread(self._evaluate, note, round_)
            await asyncio.to_thread(self._record_load)
        except Exception:
            log.exception("incident evaluation failed")
            ok = False
        try:
            views = await asyncio.to_thread(self._load, ids)
        except Exception:
            log.exception("loading new events failed")
            return False
        if views:
            self.broadcaster.publish(views)
        for listener in self.listeners:
            listener()
        return ok

    def _evaluate(self, note: Note | None, round_: Round | None = None) -> list[uuid.UUID]:
        with transaction(self.factory) as session:
            now = self.clock.now()
            # Sources removed while this refresh synced them must not come back.
            retire_unconfigured_sources(session, [s.name for s in self.sources], now)
            apply_declared_relations(session, self.declared)
            self.overlay.apply(session, now)
            created = []
            if note is not None:
                event = EventRow(at=now, kind=note.kind, detail=note.detail, simulated=True)
                session.add(event)
                created.append(event)
            if round_ is not None:  # after a round of reading, not a rehearsal's step
                cut_off = round_.outage is not None
                affected = mask_round(session, round_.started) if cut_off else None
                created += track_observer(session, now, affected, round_.outage or ())
            created += evaluate(session, now)
            session.flush()
            prune_events(session, self.event_retention)
            prune_incidents(session, self.resolved_incident_retention)
            return [e.id for e in created]

    def _load(self, ids: list[uuid.UUID]) -> list[EventView]:
        """Events in creation order (ids are monotonic)."""
        if not ids:
            return []
        with self.factory() as session:
            rows = session.scalars(
                select(EventRow).where(EventRow.id.in_(ids)).order_by(EventRow.id)
            )
            return event_views(session, list(rows))

    def _record_load(self) -> None:
        """Load into its five-minute steps (ADR 0030), in a transaction of its own after
        the evaluation; never at the cost of the round."""
        try:
            readings = self.loads()
            if not readings:
                self._load_recorded.clear()
                return
            with transaction(self.factory) as session:
                rows = session.execute(
                    select(SourceRow.name, ResourceRow.external_id, ResourceRow.id)
                    .join(SourceRow, SourceRow.id == ResourceRow.source_id)
                    .where(ResourceRow.removed_at.is_(None))
                )
                by_key = {(name, ext): rid for name, ext, rid in rows}
                current = {by_key[k]: load for k, load in readings.items() if k in by_key}
                recorded = {rid: at for rid, at in self._load_recorded.items() if rid in current}
                record_load(session, current, recorded)
            # Only what was written counts as recorded; what is gone is forgotten.
            self._load_recorded = recorded
        except Exception:
            log.exception("recording the load failed")

    def loads(self) -> dict[tuple[str, str], Load]:
        """The latest load by source name and external id (ADR 0018)."""
        return {
            (s.name, external_id): load
            for s in self.sources
            for external_id, load in s.connector.load().items()
        }

    def recent_checks(self, source_name: str, external_id: str) -> list[CheckRecord]:
        """The last checks of a resource, from the connector that runs them."""
        for s in self.sources:
            if s.name == source_name:
                return list(s.connector.recent_checks(external_id))
        return []

    def replace_sources(self, sources: list[ConfiguredSource]) -> None:
        """Swap the sources without waiting for a running refresh: it finishes with the
        sources it started with, and its evaluation retires the removed ones."""
        self.sources = sources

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

    async def _toggle(self, name: str, on: bool) -> None:
        if (name in self._connector.active_faults) == on:
            return
        kind = EventKind.SIMULATION_STARTED if on else EventKind.SIMULATION_STOPPED
        change = self._connector.activate if on else self._connector.deactivate
        ok = await self._runtime.refresh(Note(kind, self._title(name)), change=lambda: change(name))
        if not ok:
            raise SimulationFailedError(name)

    async def activate(self, name: str) -> SimulationView:
        self._title(name)  # unknown names fail before anything changes
        await self._toggle(name, True)
        return self.view()

    async def deactivate(self, name: str) -> SimulationView:
        self._title(name)
        await self._toggle(name, False)
        return self.view()

    async def clear(self) -> SimulationView:
        for name in self._connector.active_faults:
            await self._toggle(name, False)
        return self.view()


class ConnectorGateway:
    """SourceGateway for the diagnosis tools: read-only views onto the connectors."""

    def __init__(self, sources: Callable[[], list[ConfiguredSource]]) -> None:
        self._sources = sources
        """The current sources; they change when the console settings do."""

    def _connector(self, source_name: str) -> Connector:
        for source in self._sources():
            if source.name == source_name:
                return source.connector
        raise KeyError(source_name)

    def capabilities(self, source_name: str) -> frozenset[Capability]:
        try:
            return self._connector(source_name).capabilities
        except KeyError:
            return frozenset()

    async def live_status(self, source_name: str, external_id: str) -> list[LiveSignal]:
        observations = await self._connector(source_name).get_status_of(external_id)
        return [
            LiveSignal(
                signal=o.signal,
                status=o.status,
                observed_at=o.observed_at,
                ttl_seconds=o.ttl_seconds,
                detail=o.detail,
                simulated=o.simulated,
            )
            for o in observations
            if o.external_id == external_id
        ]

    async def logs(
        self, source_name: str, external_id: str, since: datetime, limit: int
    ) -> list[LogLine]:
        entries = await self._connector(source_name).query_logs(external_id, since, limit)
        return [
            LogLine(at=e.at, level=e.level, message=e.message, simulated=e.simulated)
            for e in entries
        ]


def build_simulation(settings: Settings, runtime: Runtime) -> SimulationController | None:
    """Simulation is offered only for the bundled mock source, never for real sources."""
    if not settings.simulation:
        return None
    for source in runtime.sources:
        if isinstance(source.connector, MockConnector) and source.connector.faults:
            return MockSimulation(source, source.connector, runtime)
    return None
