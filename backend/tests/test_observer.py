"""Nexus3d itself cut off (homelab test 2026-11-03, ADR 0029 addendum): when most outside
checks and a local source fail in the same round and the self-test finds the
observer's own network at fault, that is one cause. What failed is unknown, not down;
one incident and one message, not one per resource."""

import asyncio
from collections.abc import Sequence
from datetime import timedelta
from typing import ClassVar

import httpx2
import pytest
from sqlalchemy import select

from nexus3d.alerts.engine import Inventory, Scope, incident_conditions, source_conditions
from nexus3d.connectors.base import (
    Connector,
    InventorySnapshot,
    ResourceRecord,
    StatusObservation,
)
from nexus3d.db import SessionFactory
from nexus3d.domain import Capability, EventKind, IncidentState, ResourceType, Status
from nexus3d.domain.clock import FixedClock
from nexus3d.incidents.broadcast import Broadcaster
from nexus3d.incidents.detection import OBSERVER, OBSERVER_TITLE
from nexus3d.incidents.models import EventRow, IncidentMemberRow, IncidentRow
from nexus3d.inventory.models import ResourceRow
from nexus3d.inventory.queries import current_state, get_resource, list_resources
from nexus3d.observer import (
    OBSERVER_DETAIL,
    RoundOutcome,
    SelfTest,
    _reach,
    default_gateway,
)
from nexus3d.sources import ConfiguredSource, Runtime

SITES = ["site:shop", "site:blog", "site:mail"]


class FakeProbe(Connector):
    """Outside checks: websites, as the probe reports them."""

    kind: ClassVar[str] = "probe"
    capabilities: ClassVar[frozenset[Capability]] = frozenset(
        {Capability.SYNC_RESOURCES, Capability.GET_STATUS}
    )

    def __init__(self, clock: FixedClock) -> None:
        self.clock = clock
        self.status: dict[str, Status] = dict.fromkeys(SITES, Status.HEALTHY)
        self.rounds: dict[str, int] = dict.fromkeys(SITES, 0)

    async def sync_resources(self) -> InventorySnapshot:
        return InventorySnapshot(
            resources=[ResourceRecord(s, ResourceType.WEBSITE, s) for s in SITES]
            + [ResourceRecord("dns:shop.example", ResourceType.DNS_RECORD, "shop.example")],
            relations=[],
        )

    async def get_status(self) -> Sequence[StatusObservation]:
        out = []
        for site in SITES:
            status = self.status[site]
            failed = status is Status.DOWN
            self.rounds[site] = self.rounds[site] + 1 if failed else 0
            unconfirmed = failed and self.rounds[site] < 2  # as the probe confirms
            out.append(
                StatusObservation(
                    site,
                    "http",
                    Status.DEGRADED if unconfirmed else status,
                    self.clock.now(),
                    120,
                    detail="connection timed out" if failed else None,
                    unconfirmed=unconfirmed,
                )
            )
        return out

    async def close(self) -> None:
        pass


class FakeDocker(Connector):
    """A local source: a Docker host on the LAN."""

    kind: ClassVar[str] = "docker"
    capabilities: ClassVar[frozenset[Capability]] = frozenset(
        {Capability.SYNC_RESOURCES, Capability.GET_STATUS}
    )

    def __init__(self, clock: FixedClock) -> None:
        self.clock = clock
        self.cut_off = False

    def _check(self) -> None:
        if self.cut_off:
            raise httpx2.ConnectError("no route to host")

    async def sync_resources(self) -> InventorySnapshot:
        self._check()
        return InventorySnapshot(
            resources=[ResourceRecord("redis", ResourceType.CONTAINER, "redis")], relations=[]
        )

    async def get_status(self) -> Sequence[StatusObservation]:
        self._check()
        return [StatusObservation("redis", "state", Status.HEALTHY, self.clock.now(), 120)]

    async def close(self) -> None:
        pass


class Observer:
    """The network at the observer, and its self-test."""

    def __init__(self, clock: FixedClock) -> None:
        self.probe = FakeProbe(clock)
        self.docker = FakeDocker(clock)
        self.self_test = SelfTest(gateway=True, dns=True)
        self.tested = 0

    def cut(self) -> None:
        """The cable at the observer is pulled: nothing outside, nothing on the LAN."""
        self.probe.status = dict.fromkeys(SITES, Status.DOWN)
        self.docker.cut_off = True
        self.self_test = SelfTest(gateway=False, dns=False)

    def mend(self) -> None:
        self.probe.status = dict.fromkeys(SITES, Status.HEALTHY)
        self.docker.cut_off = False
        self.self_test = SelfTest(gateway=True, dns=True)

    async def test(self, names: tuple[str, ...], target: tuple[str, int] | None) -> SelfTest:
        self.tested += 1
        assert names == ("shop.example",)
        return self.self_test


@pytest.fixture
def setup(session_factory: SessionFactory, clock: FixedClock) -> tuple[Runtime, Observer]:
    observer = Observer(clock)
    runtime = Runtime(
        [ConfiguredSource("websites", observer.probe), ConfiguredSource("lab", observer.docker)],
        session_factory,
        clock,
        Broadcaster(),
    )
    runtime.self_test = observer.test
    return runtime, observer


def _round(runtime: Runtime, clock: FixedClock) -> None:
    clock.set(clock.now() + timedelta(seconds=30))
    assert asyncio.run(runtime.refresh())


def _statuses(factory: SessionFactory, clock: FixedClock) -> dict[str, Status]:
    with factory() as session:
        names = {r.id: r.external_id for r in session.scalars(select(ResourceRow))}
        return {names[rid]: s.status for rid, s in current_state(session, clock.now()).items()}


def _open(factory: SessionFactory) -> list[IncidentRow]:
    with factory() as session:
        rows = list(
            session.scalars(select(IncidentRow).where(IncidentRow.state == IncidentState.OPEN))
        )
        session.expunge_all()
        return rows


def _alerts(factory: SessionFactory) -> tuple[list[str], list[str]]:
    with factory() as session:
        resources = {r.id: r for r in session.scalars(select(ResourceRow))}
        inv = Inventory(resources=resources, parents={})
        incidents = incident_conditions(session, Scope({}, {}), inv)
        sources = source_conditions(session)
        return [c.title for c in incidents.values()], [c.title for c in sources.values()]


def test_a_network_outage_at_the_observer_is_one_incident(
    setup: tuple[Runtime, Observer], session_factory: SessionFactory, clock: FixedClock
) -> None:
    runtime, observer = setup
    _round(runtime, clock)
    assert set(_statuses(session_factory, clock).values()) == {Status.HEALTHY, Status.UNKNOWN}

    observer.cut()
    for _ in range(3):  # also once the probe has confirmed its failures
        _round(runtime, clock)
        statuses = _statuses(session_factory, clock)
        assert all(statuses[s] is Status.UNKNOWN for s in SITES), statuses
        assert Status.DOWN not in statuses.values()
        incidents = _open(session_factory)
        assert [(i.title, i.cause) for i in incidents] == [(OBSERVER_TITLE, OBSERVER)]
        # One message: the incident rule fires once; the source rule says nothing of
        # "lab cannot be read", which the outage explains.
        assert _alerts(session_factory) == ([OBSERVER_TITLE], [])

    with session_factory() as session:
        (incident,) = _open(session_factory)
        members = {
            m.resource_id
            for m in session.scalars(
                select(IncidentMemberRow).where(IncidentMemberRow.incident_id == incident.id)
            )
        }
        names = {r.external_id for r in session.scalars(select(ResourceRow)) if r.id in members}
        assert names == {*SITES, "redis"}
        opened = list(
            session.scalars(select(EventRow).where(EventRow.kind == EventKind.INCIDENT_OPENED))
        )
        assert len(opened) == 1
        assert (
            opened[0].detail == f"{OBSERVER_TITLE} (no route to the gateway, names do not resolve)"
        )

    observer.mend()
    _round(runtime, clock)
    statuses = _statuses(session_factory, clock)
    assert all(statuses[s] is Status.HEALTHY for s in SITES)
    assert _open(session_factory) == []
    assert _alerts(session_factory) == ([], [])
    with session_factory() as session:
        kinds = [
            e.kind
            for e in session.scalars(select(EventRow).where(EventRow.incident_id.is_not(None)))
        ]
    assert kinds == [EventKind.INCIDENT_OPENED, EventKind.INCIDENT_RESOLVED]


def test_what_could_not_be_checked_says_why(
    setup: tuple[Runtime, Observer], session_factory: SessionFactory, clock: FixedClock
) -> None:
    runtime, observer = setup
    _round(runtime, clock)
    observer.cut()
    _round(runtime, clock)
    with session_factory() as session:
        page = list_resources(session, clock.now())
        shop = next(r for r in page.items if r.external_id == "site:shop")
        detail = get_resource(session, shop.id, clock.now())
    assert shop.status is Status.UNKNOWN
    assert detail is not None
    assert [s.detail for s in detail.signals] == [OBSERVER_DETAIL]


def test_when_the_self_test_passes_the_outage_is_real(
    setup: tuple[Runtime, Observer], session_factory: SessionFactory, clock: FixedClock
) -> None:
    runtime, observer = setup
    _round(runtime, clock)
    observer.cut()
    observer.self_test = SelfTest(gateway=True, dns=True)  # Nexus3d's own network is fine
    _round(runtime, clock)
    _round(runtime, clock)
    statuses = _statuses(session_factory, clock)
    assert all(statuses[s] is Status.DOWN for s in SITES)
    assert observer.tested == 2
    assert all(i.cause is None for i in _open(session_factory))
    assert len(_open(session_factory)) == len(SITES)


def test_a_few_failures_run_no_self_test(
    setup: tuple[Runtime, Observer], session_factory: SessionFactory, clock: FixedClock
) -> None:
    runtime, observer = setup
    _round(runtime, clock)
    observer.probe.status["site:shop"] = Status.DOWN
    observer.docker.cut_off = True  # and a local source: still not most outside checks
    for _ in range(2):
        _round(runtime, clock)
    assert observer.tested == 0
    assert _statuses(session_factory, clock)["site:shop"] is Status.DOWN
    assert [i.title for i in _open(session_factory)] == ["site:shop down"]


def test_what_was_down_before_stays_down(
    setup: tuple[Runtime, Observer], session_factory: SessionFactory, clock: FixedClock
) -> None:
    runtime, observer = setup
    _round(runtime, clock)
    observer.probe.status["site:shop"] = Status.DOWN
    _round(runtime, clock)
    _round(runtime, clock)
    assert [i.title for i in _open(session_factory)] == ["site:shop down"]
    observer.cut()
    _round(runtime, clock)
    statuses = _statuses(session_factory, clock)
    assert statuses["site:shop"] is Status.DOWN  # its incident is not told as resolved
    assert statuses["site:blog"] is Status.UNKNOWN
    assert sorted(i.title for i in _open(session_factory)) == sorted(
        [OBSERVER_TITLE, "site:shop down"]
    )


def test_a_rehearsal_step_leaves_the_outage_alone(
    setup: tuple[Runtime, Observer], session_factory: SessionFactory, clock: FixedClock
) -> None:
    runtime, observer = setup
    _round(runtime, clock)
    observer.cut()
    _round(runtime, clock)
    assert asyncio.run(runtime.reevaluate())
    assert [i.cause for i in _open(session_factory)] == [OBSERVER]


@pytest.mark.parametrize(
    ("outcome", "suspicious"),
    [
        (RoundOutcome(3, 2, 1, 1, ()), True),
        (RoundOutcome(3, 2, 1, 0, ()), False),  # nothing local failed: the internet
        (RoundOutcome(4, 2, 2, 1, ()), False),  # half is not most
        (RoundOutcome(1, 1, 1, 1, ()), False),  # one outside check tells little
        (RoundOutcome(0, 0, 2, 2, ()), True),  # no outside checks: every local source
        (RoundOutcome(0, 0, 3, 2, ()), False),
        (RoundOutcome(0, 0, 1, 1, ()), False),
    ],
)
def test_when_a_round_is_suspicious(outcome: RoundOutcome, suspicious: bool) -> None:
    assert outcome.suspicious is suspicious


ROUTES = """Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT
eth0\t00000000\t010200C0\t0003\t0\t0\t0\t00000000\t0\t0\t0
eth0\t000200C0\t00000000\t0001\t0\t0\t0\t00FFFFFF\t0\t0\t0
"""


def test_the_default_gateway_from_the_routing_table() -> None:
    assert default_gateway(ROUTES) == "192.0.2.1"
    without = "\n".join(ROUTES.splitlines()[::2])  # the header and the LAN only
    assert default_gateway(without) == ""


def test_the_self_test_fails_only_on_a_clear_no() -> None:
    assert not SelfTest(gateway=None, dns=None).failed  # cannot tell: not cut off
    assert not SelfTest(gateway=True, dns=True, target=True).failed
    assert SelfTest(gateway=True, dns=False).failed
    assert SelfTest(gateway=None, dns=None, target=False).reasons() == [
        "the self-test target is unreachable"
    ]


def test_a_refusal_is_an_answer() -> None:
    async def closed_port() -> bool | None:
        server = await asyncio.start_server(lambda *_: None, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        server.close()
        await server.wait_closed()
        return await _reach("127.0.0.1", port, 1.0)

    assert asyncio.run(closed_port()) is True
