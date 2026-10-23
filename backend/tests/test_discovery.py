"""Devices around agent hosts (ADR 0027): the agent's report checked, what the console
keeps of it, and the resources it becomes."""

import asyncio
import json
from collections.abc import Mapping
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select

from nexus3d.config import AgentSourceConfig
from nexus3d.connectors.agent import AgentConnector, device_id, lan_id
from nexus3d.connectors.discovery import (
    MAX_DEVICES,
    MAX_KEPT,
    Neighbourhood,
    Report,
    Sighting,
    parse_report,
)
from nexus3d.db import SessionFactory, transaction
from nexus3d.domain import RelationType, ResourceType
from nexus3d.domain.clock import FixedClock
from nexus3d.inventory.models import ResourceRow, SourceRow
from nexus3d.main import create_app
from tests.support import make_settings, sign_in
from tests.test_agents import Agent, Pipe, _connected, _hub, _server, run

OFFERED = [
    "ping",
    "host_info",
    "list_containers",
    "list_networks",
    "container_logs",
    "container_stats",
]

ROUTER = "02:00:00:00:00:01"
NAS = "02:00:00:00:00:20"
HOST = "02:00:00:00:00:aa"


def report(*devices: dict[str, Any], interfaces: list[dict[str, Any]] | None = None) -> bytes:
    return json.dumps(
        {
            "interfaces": interfaces
            if interfaces is not None
            else [{"name": "eth0", "mac": HOST, "subnets": ["192.0.2.0/24", "2001:db8::/64"]}],
            "devices": list(devices),
        }
    ).encode()


def device(
    mac: str, *addresses: str, reachable: bool = False, name: str | None = None
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "mac": mac,
        "addresses": list(addresses),
        "subnets": ["192.0.2.0/24"],
        "reachable": reachable,
    }
    if name is not None:
        out["name"] = name
    return out


# --- the report ---


def test_a_report_keeps_only_what_fits() -> None:
    parsed = parse_report(
        report(
            device(ROUTER, "192.0.2.1", "2001:db8::1", reachable=True, name="router.example.org"),
            device(NAS, "192.0.2.20", "198.51.100.7", name="<b>nas</b>"),  # one address outside
            device("02:00:00:00:00:30", "203.0.113.5"),  # nothing inside the host's subnets
            device("not-a-mac", "192.0.2.40"),
            device("02:00:00:00:00:41", "192.0.2.41/32"),
            device(HOST, "192.0.2.10"),  # the host itself
            device(ROUTER, "192.0.2.99"),  # the same device twice: the first counts
            "garbage",  # type: ignore[arg-type]
            interfaces=[
                {"name": "eth0", "mac": HOST, "subnets": ["192.0.2.0/24", "2001:db8::/64"]},
                {"name": "bad name; rm", "mac": "02:00:00:00:00:bb", "subnets": ["203.0.113.0/24"]},
                {
                    "name": "eth1",
                    "mac": "02:00:00:00:00:cc",
                    "subnets": ["198.51.100.1/24", "127.0.0.0/8"],
                },
            ],
        )
    )
    assert parsed.subnets == (("192.0.2.0/24", "eth0"), ("2001:db8::/64", "eth0"))
    assert {HOST, "02:00:00:00:00:bb", "02:00:00:00:00:cc"} <= parsed.macs
    assert parsed.devices == (
        Sighting(
            ROUTER,
            ("192.0.2.1", "2001:db8::1"),
            ("192.0.2.0/24", "2001:db8::/64"),
            True,
            "router.example.org",
        ),
        Sighting(NAS, ("192.0.2.20",), ("192.0.2.0/24",), False, None),
    )


@pytest.mark.parametrize("body", [b"[]", b'"x"', b"not json", b"null"])
def test_a_body_that_is_no_report_is_refused(body: bytes) -> None:
    with pytest.raises(ValueError):
        parse_report(body)


def test_a_report_is_bounded() -> None:
    many = [
        device(f"02:00:00:01:{i // 256:02x}:{i % 256:02x}", f"192.0.2.{i % 250 + 1}")
        for i in range(MAX_DEVICES + 300)
    ]
    one = device(NAS, *[f"192.0.2.{i}" for i in range(1, 40)])
    parsed = parse_report(report(one, *many))
    assert len(parsed.devices) == MAX_DEVICES
    assert len(parsed.devices[0].addresses) == 8


# --- what the console keeps ---


def sighting(mac: str, address: str = "192.0.2.1", subnet: str = "192.0.2.0/24") -> Sighting:
    return Sighting(mac, (address,), (subnet,), False, None)


def lan_report(*sightings: Sighting, macs: frozenset[str] = frozenset({HOST})) -> Report:
    return Report(macs, (("192.0.2.0/24", "eth0"),), sightings)


def test_a_device_stays_a_day_after_it_was_last_seen(clock: FixedClock) -> None:
    hood = Neighbourhood()
    hood.record("pve-01", lan_report(sighting(ROUTER)), [], [], clock.now())
    clock.set(clock.now() + timedelta(hours=23))
    hood.record("pve-01", lan_report(), [], [], clock.now())  # the kernel forgot it
    assert [k.sighting.mac for k in hood.devices("pve-01", clock.now())] == [ROUTER]
    clock.set(clock.now() + timedelta(hours=2))
    hood.record("pve-01", lan_report(), [], [], clock.now())
    assert hood.devices("pve-01", clock.now()) == []


def test_a_device_seen_by_two_servers_appears_once(clock: FixedClock) -> None:
    hood = Neighbourhood()
    now = clock.now()
    hood.record(
        "pve-02", lan_report(sighting(ROUTER), macs=frozenset({"02:00:00:00:00:b2"})), [], [], now
    )
    hood.record("pve-01", lan_report(sighting(ROUTER)), [], [], now)
    assert [k.sighting.mac for k in hood.devices("pve-01", now)] == [ROUTER]
    assert hood.devices("pve-02", now) == []
    assert hood.seen_by(ROUTER, now) == ["pve-01", "pve-02"]
    # Excluded where it would be shown: then it is not shown under the next either
    # only if that one excludes it too (the console excludes it on both).
    hood.record("pve-01", lan_report(sighting(ROUTER)), [], [ROUTER], now)
    assert hood.devices("pve-01", now) == []
    assert [k.sighting.mac for k in hood.devices("pve-02", now)] == [ROUTER]


def test_an_agent_host_is_never_a_device(clock: FixedClock) -> None:
    hood = Neighbourhood()
    now = clock.now()
    other = "02:00:00:00:00:b2"
    hood.record("pve-02", lan_report(macs=frozenset({other})), [], [], now)
    hood.record("pve-01", lan_report(sighting(other), sighting(NAS, "192.0.2.20")), [], [], now)
    assert [k.sighting.mac for k in hood.devices("pve-01", now)] == [NAS]


def test_addresses_inside_docker_networks_are_ignored(clock: FixedClock) -> None:
    hood = Neighbourhood()
    now = clock.now()
    # Without host networking the agent sees only Docker's bridge and its gateway.
    bridge = Report(
        frozenset({HOST}),
        (("172.17.0.0/16", "eth0"),),
        (sighting(ROUTER, "172.17.0.1", "172.17.0.0/16"),),
    )
    hood.record("pve-01", bridge, ["172.17.0.0/16", "not a subnet"], [], now)
    summary = hood.summary("pve-01", now)
    assert summary is not None and not summary.sees_lan and summary.devices == 0
    assert hood.lans("pve-01") == ()
    assert hood.summary("nas-01", now) is None


def test_a_lan_that_keeps_inventing_devices_is_bounded(clock: FixedClock) -> None:
    hood = Neighbourhood()
    for batch in range(3):
        devices = [
            sighting(f"02:00:{batch:02x}:00:{i // 256:02x}:{i % 256:02x}") for i in range(1000)
        ]
        hood.record("pve-01", lan_report(*devices), [], [], clock.now())
        clock.set(clock.now() + timedelta(minutes=1))
    kept = hood.devices("pve-01", clock.now())
    assert len(kept) == MAX_KEPT
    # The oldest went: of the first batch only what still fits.
    first = sum(1 for k in kept if k.sighting.mac.startswith("02:00:00:"))
    assert first == MAX_KEPT - 2000


def test_forgotten_servers_leave_nothing(clock: FixedClock) -> None:
    hood = Neighbourhood()
    hood.record("pve-01", lan_report(sighting(ROUTER)), [], [], clock.now())
    hood.keep(["nas-01"])
    assert hood.summary("pve-01", clock.now()) is None
    assert hood.seen_by(ROUTER, clock.now()) == []


# --- the connector ---


DOCKER: dict[str, Any] = {
    "ping": "OK",
    "host_info": {"Name": "pve-01"},
    "list_containers": [],
    "list_networks": [
        {"Name": "bridge", "IPAM": {"Config": [{"Subnet": "172.17.0.0/16"}]}},
    ],
}


class Ops:
    def __init__(self, neighbours: bytes | Exception) -> None:
        self.neighbours = neighbours
        self.calls: list[str] = []

    async def call(
        self, op: str, params: Mapping[str, str | int] | None = None
    ) -> tuple[int, bytes]:
        self.calls.append(op)
        if op == "neighbours":
            if isinstance(self.neighbours, Exception):
                raise self.neighbours
            return 200, self.neighbours
        return 200, json.dumps(DOCKER[op]).encode()

    async def close(self) -> None:
        pass


def connector(
    clock: FixedClock,
    ops: Ops,
    hood: Neighbourhood,
    *,
    offers: bool = True,
    discovery: bool = True,
    excluded: tuple[str, ...] = (),
) -> AgentConnector:
    return AgentConnector(
        "pve-01",
        clock,
        ops,
        neighbourhood=hood,
        offers=lambda op: offers and op == "neighbours",
        discovery=discovery,
        excluded=excluded,
        zone="lab",
    )


def test_devices_and_their_lan_become_resources(clock: FixedClock) -> None:
    ops = Ops(
        report(
            device(ROUTER, "192.0.2.1", reachable=True, name="router.example.org"),
            device(NAS, "192.0.2.20"),
        )
    )
    c = connector(clock, ops, Neighbourhood())
    snapshot = asyncio.run(c.sync_resources())
    by_id = {r.external_id: r for r in snapshot.resources}
    assert c.kind == "docker"  # the stored source keeps its resources
    router = by_id[device_id(ROUTER)]
    assert router.type == ResourceType.DEVICE and router.name == "router.example.org"
    assert router.zone == "lab"
    assert (
        router.attributes["mac"] == ROUTER and router.attributes["discovered"] == "neighbour table"
    )
    assert router.attributes["name_from"] == "reverse DNS"
    assert by_id[device_id(NAS)].name == "192.0.2.20"
    lan = by_id[lan_id("192.0.2.0/24")]
    assert lan.type == ResourceType.NETWORK and lan.attributes["interface"] == "eth0"
    edges = {(r.from_external_id, r.to_external_id, r.type) for r in snapshot.relations}
    assert ("host", lan_id("192.0.2.0/24"), RelationType.MEMBER_OF) in edges
    assert (device_id(NAS), lan_id("192.0.2.0/24"), RelationType.MEMBER_OF) in edges
    # Discovered devices are not monitored: no status of their own.
    status = asyncio.run(c.get_status())
    assert not any(o.external_id.startswith("device:") for o in status)


def test_excluded_devices_are_left_out(clock: FixedClock) -> None:
    ops = Ops(report(device(ROUTER, "192.0.2.1"), device(NAS, "192.0.2.20")))
    snapshot = asyncio.run(connector(clock, ops, Neighbourhood(), excluded=(NAS,)).sync_resources())
    ids = {r.external_id for r in snapshot.resources}
    assert device_id(ROUTER) in ids and device_id(NAS) not in ids


def test_discovery_off_or_not_offered_asks_nothing(clock: FixedClock) -> None:
    for discovery, offers in ((False, True), (True, False)):
        ops = Ops(report(device(ROUTER, "192.0.2.1")))
        c = connector(clock, ops, Neighbourhood(), discovery=discovery, offers=offers)
        snapshot = asyncio.run(c.sync_resources())
        assert "neighbours" not in ops.calls
        assert not any(r.external_id.startswith(("device:", "lan:")) for r in snapshot.resources)


@pytest.mark.parametrize("failure", [ConnectionError("unavailable"), TimeoutError(), b"not json"])
def test_a_failed_discovery_never_fails_the_server(clock: FixedClock, failure: Any) -> None:
    hood = Neighbourhood()
    first = Ops(report(device(ROUTER, "192.0.2.1")))
    asyncio.run(connector(clock, first, hood).sync_resources())
    clock.set(clock.now() + timedelta(minutes=1))
    snapshot = asyncio.run(connector(clock, Ops(failure), hood).sync_resources())
    ids = {r.external_id for r in snapshot.resources}
    assert "host" in ids  # Docker was read
    assert device_id(ROUTER) in ids  # and what was found stays


# --- settings ---


def test_excluded_hardware_addresses_are_normalised() -> None:
    config = AgentSourceConfig(
        kind="agent",
        name="pve-01",
        excluded=["02-00-00-00-00-AA", "02:00:00:00:00:aa", " 02:00:00:00:00:01 "],
    )
    assert config.excluded == ["02:00:00:00:00:01", "02:00:00:00:00:aa"]
    assert config.discovery is True
    for bad in ["02:00:00:00:00", "zz:00:00:00:00:00", "192.0.2.1"]:
        with pytest.raises(ValidationError):
            AgentSourceConfig(kind="agent", name="pve-01", excluded=[bad])


# --- the hub: which agents offer discovery ---


def test_the_hub_asks_only_agents_that_offer_discovery(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    async def test() -> None:
        hub = _hub(session_factory, clock)
        pipe = Pipe()
        serving = asyncio.create_task(hub.serve(pipe))
        token = _server(session_factory, clock, "pve-01")
        await Agent().connect(pipe, token, ops=[*OFFERED, "neighbours", "exec"])
        await _connected(hub, session_factory, clock, Agent(), "nas-01")  # an older agent
        assert hub.offers("pve-01", "neighbours")
        assert not hub.offers("pve-01", "exec")  # never more than the hub knows
        assert not hub.offers("nas-01", "neighbours")  # an older agent
        assert not hub.offers("gone", "neighbours")
        await pipe.to_hub.put(None)
        await serving
        assert not hub.offers("pve-01", "neighbours")  # gone with its link

    run(test)


# --- over HTTP ---


def _device(client: TestClient, server: str, mac: str, name: str, discovered: bool = True) -> str:
    context = client.app.state.context  # type: ignore[attr-defined]
    with transaction(context.session_factory) as session:
        source = session.scalar(select(SourceRow).where(SourceRow.name == server))
        assert source is not None
        row = ResourceRow(
            source_id=source.id,
            external_id=device_id(mac),
            type=ResourceType.DEVICE,
            name=name,
            attributes={"mac": mac, "discovered": "neighbour table"} if discovered else {},
            tags=[],
            first_seen_at=context.clock.now(),
            last_seen_at=context.clock.now(),
        )
        session.add(row)
        session.flush()
        return str(row.id)


def _server_view(client: TestClient, name: str) -> dict[str, Any]:
    found: dict[str, Any] = next(
        s for s in client.get("/api/v1/agents").json() if s["name"] == name
    )
    return found


def test_discovery_is_on_by_default_and_can_be_switched_off(client: TestClient) -> None:
    assert client.post("/api/v1/agents", json={"name": "pve-01"}).status_code == 201
    view = _server_view(client, "pve-01")["discovery"]
    assert view == {
        "enabled": True,
        "state": "disconnected",
        "devices": 0,
        "reported_at": None,
        "excluded": [],
    }
    changed = client.put(
        "/api/v1/agents/pve-01/discovery",
        json={"enabled": False, "excluded": ["02-00-00-00-00-AA", NAS]},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["discovery"]["state"] == "off"
    assert [e["mac"] for e in changed.json()["discovery"]["excluded"]] == [NAS, HOST]
    exported = client.get("/api/v1/settings/export").text
    assert "discovery: false" in exported and NAS in exported
    bad = client.put("/api/v1/agents/pve-01/discovery", json={"enabled": True, "excluded": ["x"]})
    assert bad.status_code == 422
    assert client.put("/api/v1/agents/nope/discovery", json={"enabled": True}).status_code == 404
    audit = client.get("/api/v1/audit").json()
    assert any("discovery off, 2 excluded" in (e.get("detail") or "") for e in audit["items"])


def test_excluding_a_device_hides_it_under_every_server_that_sees_it(client: TestClient) -> None:
    for name in ("nas-01", "pve-01"):
        assert client.post("/api/v1/agents", json={"name": name}).status_code == 201
    context = client.app.state.context  # type: ignore[attr-defined]
    now = context.clock.now()
    for name in ("nas-01", "pve-01"):
        context.discovery.record(name, lan_report(sighting(ROUTER)), [], [], now)
    router = _device(client, "nas-01", ROUTER, "router.example.org")
    assert client.post("/api/v1/agents/exclude", json={"resource_id": router}).status_code == 204
    for name in ("nas-01", "pve-01"):
        excluded = _server_view(client, name)["discovery"]["excluded"]
        assert [e["mac"] for e in excluded] == [ROUTER]
    assert (
        _server_view(client, "nas-01")["discovery"]["excluded"][0]["name"] == "router.example.org"
    )
    # Shown under neither now.
    assert context.discovery.summary("pve-01", now).devices == 0


def test_only_discovered_devices_can_be_excluded(client: TestClient) -> None:
    assert client.post("/api/v1/agents", json={"name": "pve-01"}).status_code == 201
    declared = _device(client, "pve-01", NAS, "nas", discovered=False)
    assert client.post("/api/v1/agents/exclude", json={"resource_id": declared}).status_code == 404
    unknown = "0192f1e2-3c4d-7e5f-8a9b-0c1d2e3f4a5b"
    assert client.post("/api/v1/agents/exclude", json={"resource_id": unknown}).status_code == 404
    topology = client.get("/api/v1/topology").json()
    demo = next(r for r in topology["resources"])
    assert (
        client.post("/api/v1/agents/exclude", json={"resource_id": demo["id"]}).status_code == 404
    )


def test_a_server_from_nexus_yaml_is_changed_there(tmp_path: Path, clock: FixedClock) -> None:
    config = tmp_path / "nexus.yaml"
    config.write_text(yaml.safe_dump({"sources": [{"kind": "agent", "name": "pve-01"}]}))
    url = f"sqlite:///{tmp_path / 'nexus3d.db'}"
    with TestClient(create_app(make_settings(url, config=config), clock)) as client:
        sign_in(client)
        view = _server_view(client, "pve-01")
        assert view["fixed"] and view["discovery"]["enabled"]
        changed = client.put("/api/v1/agents/pve-01/discovery", json={"enabled": False})
        assert changed.status_code == 409
        router = _device(client, "pve-01", ROUTER, "router")
        assert (
            client.post("/api/v1/agents/exclude", json={"resource_id": router}).status_code == 409
        )
