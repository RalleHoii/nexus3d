"""Load of resources where a source reports it (ADR 0018): containers through an
agent's one-shot stats, and the demo's."""

import asyncio
import json
from collections.abc import Iterator, Mapping
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexus3d.connectors import docker
from nexus3d.connectors.docker import DockerConnector
from nexus3d.connectors.mock.connector import MockConnector
from nexus3d.connectors.mock.scenario import load_scenario
from nexus3d.connectors.stats import Reading, parse_stats
from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from tests.support import make_settings, sign_in
from tests.test_access import _as, _group, _member

GIB = 1 << 30


def stats(
    container: int, system: int, *, cpus: Any = 4, usage: Any = GIB, cache: int = 0
) -> dict[str, Any]:
    return {
        "cpu_stats": {
            "cpu_usage": {"total_usage": container},
            "system_cpu_usage": system,
            "online_cpus": cpus,
        },
        "memory_stats": {"usage": usage, "limit": 4 * GIB, "stats": {"inactive_file": cache}},
    }


# --- reading Docker's answer ---


def test_cpu_comes_from_two_readings_and_memory_leaves_out_the_cache(clock: FixedClock) -> None:
    body = json.dumps(stats(10_000, 1_000_000, cache=GIB // 4)).encode()
    first, reading = parse_stats(body, None, clock.now())
    assert first.cpu is None  # one-shot: nothing to compare with yet
    assert first.cpus == 4 and first.memory == GIB - GIB // 4 and first.memory_limit == 4 * GIB
    assert reading == Reading(10_000, 1_000_000)
    # A quarter of the host's time over 4 cores: one core busy.
    later = json.dumps(stats(260_000, 2_000_000)).encode()
    second, _ = parse_stats(later, reading, clock.now())
    assert second.cpu == pytest.approx(1.0)


def test_untrusted_numbers_are_dropped_not_guessed(clock: FixedClock) -> None:
    before = Reading(10, 100)
    for bad in (
        stats(True, 200),  # type: ignore[arg-type]
        stats(-5, 200),
        stats("50", 200),  # type: ignore[arg-type]
        stats(50, 100),  # no time passed on the host
        stats(5, 200),  # the counter went backwards (container restarted)
    ):
        load, _ = parse_stats(json.dumps(bad).encode(), before, clock.now())
        assert load.cpu is None
    # More than all cores is capped; no limit (about 2^63) is no limit.
    huge = stats(10**12, 200) | {"memory_stats": {"usage": GIB, "limit": 2**63 - 1}}
    load, _ = parse_stats(json.dumps(huge).encode(), before, clock.now())
    assert load.cpu == 4.0 and load.memory_limit is None
    load, _ = parse_stats(
        json.dumps(stats(20, 200, cpus=False, usage=-1)).encode(), before, clock.now()
    )
    assert load.cpus is None and load.cpu is None and load.memory is None
    # cgroup v1 names the cache differently; older daemons count cores per CPU.
    v1 = stats(20, 200, cpus=None) | {
        "memory_stats": {"usage": GIB, "stats": {"total_inactive_file": GIB // 2}}
    }
    v1["cpu_stats"]["cpu_usage"]["percpu_usage"] = [1, 2]
    load, _ = parse_stats(json.dumps(v1).encode(), before, clock.now())
    assert load.cpus == 2 and load.memory == GIB // 2
    with pytest.raises(ValueError):
        parse_stats(b"not json", None, clock.now())
    with pytest.raises(ValueError):
        parse_stats(b"[" * 100_000 + b"]" * 100_000, None, clock.now())
    assert parse_stats(b"[]", None, clock.now())[0].cpu is None


# --- through an agent ---

ID_A = "a" * 64
ID_B = "b" * 64
ID_C = "c" * 64


class Ops:
    """An agent's Docker: two running containers and a stopped one."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, Mapping[str, str | int] | None]] = []
        self.cpu = {ID_A: 0, ID_B: 0}
        self.system = 0
        self.slow: set[str] = set()
        self.broken: set[str] = set()

    async def call(
        self, op: str, params: Mapping[str, str | int] | None = None
    ) -> tuple[int, bytes]:
        self.calls.append((op, params))
        if op == "list_containers":
            containers = [
                {"Id": ID_A, "Names": ["/api"], "State": "running"},
                {"Id": ID_B, "Names": ["/db"], "State": "running"},
                {"Id": ID_C, "Names": ["/old"], "State": "exited"},
            ]
            return 200, json.dumps(containers).encode()
        if op == "container_stats":
            cid = str((params or {})["id"])
            if cid in self.slow:
                await asyncio.sleep(10)
            if cid in self.broken:
                raise ConnectionError("gone")
            return 200, json.dumps(stats(self.cpu[cid], self.system, cpus=2)).encode()
        return 200, b'"OK"'

    async def close(self) -> None:
        pass


def test_an_agent_reports_the_load_of_running_containers(clock: FixedClock) -> None:
    ops = Ops()
    connector = DockerConnector(None, clock, ops=ops)

    async def go() -> None:
        await connector.get_status()
        assert set(connector.load()) == {"container:api", "container:db"}
        assert connector.load()["container:api"].cpu is None
        assert [p for op, p in ops.calls if op == "container_stats"] == [
            {"id": ID_A},
            {"id": ID_B},
        ]
        ops.cpu = {ID_A: 500, ID_B: 0}
        ops.system = 1000
        await connector.get_status()
        assert connector.load()["container:api"].cpu == pytest.approx(1.0)
        assert connector.load()["container:db"].cpu == 0.0

    asyncio.run(go())


def test_slow_or_failing_stats_never_cost_the_status(
    clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(docker, "MEASURE_SECONDS", 0.05)
    ops = Ops()
    ops.slow = {ID_A}
    ops.broken = {ID_B}
    connector = DockerConnector(None, clock, ops=ops)

    async def go() -> None:
        observations = await connector.get_status()
        assert {o.external_id for o in observations} >= {"container:api", "container:db"}
        assert connector.load() == {}
        ops.slow, ops.broken = set(), set()
        await connector.get_status()
        assert set(connector.load()) == {"container:api", "container:db"}

    asyncio.run(go())


def test_measuring_is_bounded(clock: FixedClock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(docker, "MAX_MEASURED", 1)
    ops = Ops()
    connector = DockerConnector(None, clock, ops=ops)
    asyncio.run(connector.get_status())
    assert [p for op, p in ops.calls if op == "container_stats"] == [{"id": ID_A}]


def test_a_socket_proxy_reports_no_load(clock: FixedClock) -> None:
    connector = DockerConnector("http://proxy.example:2375", clock)
    asyncio.run(connector._measure([{"Id": ID_A, "Names": ["/api"], "State": "running"}]))
    assert connector.load() == {}


# --- the demo ---


def test_the_demo_reports_load_except_where_down(clock: FixedClock) -> None:
    mock = MockConnector(load_scenario("demo"), clock)
    asyncio.run(mock.get_status())
    load = mock.load()
    assert load["postgres"].cpus == 4 and load["postgres"].memory == 1400 << 20
    assert load["postgres"].cpu is not None and 0.7 <= load["postgres"].cpu <= 1.1
    assert "edge-vps" not in load  # hosts report none in the demo
    mock.activate("database-outage")
    asyncio.run(mock.get_status())
    assert "postgres" not in mock.load()


# --- over HTTP ---


@pytest.fixture
def client(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    with TestClient(create_app(make_settings(database_url), clock)) as c:
        sign_in(c)
        yield c


def _names(client: TestClient) -> dict[str, str]:
    topology = client.get("/api/v1/topology").json()
    return {r["id"]: r["name"] for r in topology["resources"]}


def test_the_console_serves_the_load_in_the_users_area(
    client: TestClient, clock: FixedClock
) -> None:
    names = _names(client)
    items = client.get("/api/v1/load").json()["items"]
    by_name = {names[i["resource_id"]]: i for i in items}
    assert {"postgres", "shop-api", "traefik"} <= set(by_name)
    assert by_name["postgres"]["memory_limit"] == 4096 << 20

    home = _group(client, "home", ["homeserver"])
    _member(client, "vera", "viewer", [home])
    _as(client, "vera")
    seen = {i["resource_id"] for i in client.get("/api/v1/load").json()["items"]}
    assert seen and all(
        names[i] in {"postgres", "nextcloud", "backup", "caddy", "prometheus", "grafana"}
        for i in seen
    )


def test_old_readings_are_not_shown(client: TestClient, clock: FixedClock) -> None:
    assert client.get("/api/v1/load").json()["items"]
    clock.set(clock.now() + timedelta(minutes=4))
    assert client.get("/api/v1/load").json()["items"] == []
