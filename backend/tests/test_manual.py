"""Resources declared by hand, their checks and declared relations (ADR 0016)."""

import asyncio
import gc
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from nexus3d.config import NexusConfig, load_config, parse_document
from nexus3d.connectors import probe
from nexus3d.connectors.base import StatusObservation
from nexus3d.connectors.manual import ManualCheck, ManualConnector, ManualEntry
from nexus3d.connectors.probe import tcp_check
from nexus3d.domain import ResourceType, Status
from nexus3d.domain.clock import FixedClock, SystemClock
from nexus3d.main import create_app
from nexus3d.settings import Settings
from tests.support import SETUP_TOKEN, sign_in

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


async def _listening() -> tuple[asyncio.Server, int]:
    async def accept(_r: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.close()

    server = await asyncio.start_server(accept, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


def test_tcp_check_connects_and_closes() -> None:
    async def run() -> list[tuple[Status, str]]:
        server, port = await _listening()
        try:
            return [
                await tcp_check("127.0.0.1", port),
                await tcp_check("127.0.0.1", 9),
                await tcp_check("does-not-exist.invalid", 22),
            ]
        finally:
            server.close()

    (open_, closed, unresolved) = asyncio.run(run())

    assert open_[0] is Status.HEALTHY and open_[1].startswith("port ")
    assert closed == (Status.DOWN, "port 9 refused the connection")
    assert unresolved == (Status.DOWN, "does not resolve")


def test_resources_without_a_check_report_nothing() -> None:
    async def run() -> tuple[Any, Any]:
        server, port = await _listening()
        connector = ManualConnector(
            [
                ManualEntry(
                    "router",
                    ResourceType.DEVICE,
                    "home",
                    {"ip": "192.0.2.1"},
                    ManualCheck("tcp", host="127.0.0.1", port=port),
                ),
                ManualEntry("switch", ResourceType.DEVICE, "home"),
            ],
            FixedClock(NOW),
        )
        try:
            return await connector.sync_resources(), await connector.get_status()
        finally:
            await connector.close()
            server.close()

    snapshot, status = asyncio.run(run())

    router = next(r for r in snapshot.resources if r.name == "router")
    assert router.type is ResourceType.DEVICE
    assert dict(router.attributes)["ip"] == "192.0.2.1"
    assert dict(router.attributes)["check"].startswith("TCP 127.0.0.1:")
    assert [(o.external_id, o.signal, o.status) for o in status] == [
        ("router", "tcp", Status.HEALTHY)
    ]  # the switch has no check: no observation, its status stays unknown


def _manual(*resources: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "manual", "name": "homelab", "zone": "home", "resources": list(resources)}


@pytest.mark.parametrize(
    ("resources", "reason"),
    [
        ([{"name": "a", "type": "host", "depends_on": ["b"]}], "unknown resource"),
        ([{"name": "a", "type": "host", "depends_on": ["a"]}], "itself"),
        ([{"name": "a", "type": "host"}, {"name": "a", "type": "vm"}], "unique"),
        ([{"name": "a/b", "type": "host"}], "no ./."),
        ([{"name": "a ", "type": "host"}], "no space"),
        ([{"name": "a\u202eb", "type": "host"}], "invisible"),
        ([{"name": "a\nb", "type": "host"}], "control"),
        ([{"name": "a", "type": "host", "depends_on": [" websites/x"]}], "<source>/<id>"),
        ([{"name": "a", "type": "host", "depends_on": ["x/"]}], "<source>/<id>"),
        ([{"name": "a", "type": "host", "attributes": {"wifi_psk": "x"}}], "credentials"),
        ([{"name": "a", "type": "host", "attributes": {"snmp_community": "x"}}], "credentials"),
        (
            [{"name": "a", "type": "host", "attributes": {"url": "https://u:p@nas.example/"}}],
            "values must not hold credentials",
        ),
        ([{"name": "a", "type": "host", "attributes": {"n": 2**60}}], "less than or equal"),
        ([{"name": "a", "type": "toaster"}], "Input should be"),
        ([{"name": "a", "type": "host", "attributes": {"admin_password": "x"}}], "credentials"),
        (
            [
                {
                    "name": "a",
                    "type": "host",
                    "check": {"kind": "tcp", "host": "bad host", "port": 22},
                }
            ],
            "host name",
        ),
        (
            [
                {
                    "name": "a",
                    "type": "host",
                    "check": {"kind": "tcp", "host": "192.0.2.1", "port": 0},
                }
            ],
            "greater than",
        ),
        (
            [{"name": "a", "type": "host", "check": {"kind": "http", "url": "ftp://x.example"}}],
            "http",
        ),
        ([{"name": "a", "type": "host", "check": {"kind": "icmp", "host": "192.0.2.1"}}], "tag"),
    ],
)
def test_invalid_manual_resources_are_refused(resources: list[dict[str, Any]], reason: str) -> None:
    with pytest.raises(ValidationError, match=reason):
        NexusConfig.model_validate({"sources": [_manual(*resources)]})


def test_ordinary_attributes_and_names_are_accepted() -> None:
    resource = {
        "name": "Café NAS",
        "type": "host",
        "attributes": {"author": "a", "keyboard": "us", "signal": -60, "session_count": 3},
        "check": {"kind": "tcp", "host": "nas.example.", "port": 22},  # a trailing dot is fine
        "depends_on": ["homelab/router"],  # the explicit form of a name in the source
    }
    router = {"name": "router", "type": "device"}
    config = NexusConfig.model_validate({"sources": [_manual(router, resource)]})
    assert config.sources[0].resources[1].name == "Café NAS"  # type: ignore[union-attr]


def test_declared_dependencies_are_bounded_over_all_sources() -> None:
    def source(name: str) -> dict[str, Any]:
        targets = [{"name": f"t{i}", "type": "device"} for i in range(50)]
        users = [
            {"name": f"u{i}", "type": "device", "depends_on": [f"t{j}" for j in range(50)]}
            for i in range(26)
        ]
        return {"kind": "manual", "name": name, "resources": targets + users}

    NexusConfig.model_validate({"sources": [source("a"), source("b"), source("c")]})  # 3900
    with pytest.raises(ValidationError, match="more than 5000"):
        NexusConfig.model_validate({"sources": [source(n) for n in "abcd"]})  # 5200


def test_the_file_format_accepts_manual_sources() -> None:
    config = NexusConfig.model_validate(
        parse_document(
            """
version: 1
sources:
  - name: homelab
    kind: manual
    resources:
      - { name: router, type: device, check: { kind: tcp, host: router.example, port: 443 } }
      - { name: nas, type: host, depends_on: [router] }
"""
        )
    )
    assert [r.name for r in config.sources[0].resources] == ["router", "nas"]  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("a: &x [1]\nb: *x", "aliases"),
        ("a: &x 1", "anchors"),
        ("[" * 20 + "]" * 20, "deeper"),
        ("[" * 5000 + "]" * 5000, "deeper"),  # refused before anything is built
        ("{a: " * 13 + "1" + "}" * 13, "deeper"),
        ("!!python/object/apply:os.system [x]", "tags"),
        ("a: !!binary aGVsbG8=", "tags"),
        ("%TAG ! tag:example.com,2000:\n---\na: 1", "tag directives"),
        ("a: 1\n---\nb: 2", "one document"),
        ("x" * (1024 * 1024 + 1), "larger"),
        ("[" + ",".join(["1"] * 120_000) + "]", "more than 100000 values"),
        ("a: [1, 2", "expected"),
    ],
)
def test_untrusted_documents_are_refused(text: str, reason: str) -> None:
    with pytest.raises(ValueError, match=reason):
        parse_document(text)


def test_untrusted_documents_have_only_plain_types() -> None:
    """YAML 1.1 reads `0x…`, base 60 and dates as numbers; huge or base 60 integers
    cost quadratic time. Here they stay strings, so no document is slow to read."""
    data = parse_document(
        "a: [yes, 1.5, 2024-01-01, 0x1F, 0o17, 1:30, ~, 12, -3, 1e3, '7', 123456789012345678901]"
        "\nhex: 0x" + "f" * 3600 + "\nbase60: " + ":".join(["1"] * 100_000)
    )

    assert data["a"] == [
        True,
        1.5,
        "2024-01-01",
        "0x1F",
        "0o17",
        "1:30",
        None,
        12,
        -3,
        1000.0,
        "7",
        "123456789012345678901",
    ]
    assert isinstance(data["hex"], str) and isinstance(data["base60"], str)


def test_the_largest_documents_are_read_quickly() -> None:
    # What earlier tests left in this process is not scanned by the garbage collector
    # while the parser is timed: only the parser's own work counts.
    gc.collect()
    gc.freeze()
    try:
        started = time.perf_counter()
        for text in (
            "[" + ",".join(["{}"] * 99_000) + "]",
            "\n".join(f"k{i}: v" for i in range(49_000)),
        ):
            parse_document(text)
        assert time.perf_counter() - started < 5  # about one second on a laptop
    finally:
        gc.unfreeze()


def test_the_operators_file_may_use_anchors(tmp_path: Path) -> None:
    """``nexus.yaml`` is the operator's own file and read as before: anchors are fine."""
    path = tmp_path / "nexus.yaml"
    path.write_text(
        "sources: [{name: lab, kind: manual, zone: &z home,"
        " resources: [{name: a, type: device, zone: *z}]}]"
    )
    assert load_config(path).sources[0].resources[0].zone == "home"  # type: ignore[union-attr]
    path.write_text("sources: [")
    with pytest.raises(ValueError, match=r"nexus\.yaml"):
        load_config(path)


# --- through the console ---


@pytest.fixture
def console(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    settings = Settings.model_validate(
        {
            "database_url": database_url,
            "sync_interval_seconds": 3600,
            "setup_token": SETUP_TOKEN,
            "egress_loopback": True,  # the checked ports are on 127.0.0.1
        }
    )
    with TestClient(create_app(settings, SystemClock())) as client:
        sign_in(client)
        yield client


def _topology_when(client: TestClient, ready: Any) -> dict[str, Any]:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        topology: dict[str, Any] = client.get("/api/v1/topology").json()
        if ready(topology):
            return topology
        time.sleep(0.05)
    raise AssertionError("topology never reached the expected state")


def test_declared_dependencies_reach_into_other_sources(console: TestClient) -> None:
    homelab = _manual(
        {
            "name": "router",
            "type": "device",
            "check": {"kind": "tcp", "host": "127.0.0.1", "port": 9},
        },
        {
            "name": "nas",
            "type": "host",
            "attributes": {"location": "basement"},
            "depends_on": ["router"],
        },
        {
            "name": "photos",
            "type": "service",
            "depends_on": ["nas", "demo/postgres", "demo/missing"],
        },
    )
    homelab["confirm_after"] = 1  # about dependencies: one failed check is down here
    response = console.put("/api/v1/settings/sources", json={"sources": [homelab]})
    assert response.status_code == 200, response.text

    def ready(t: dict[str, Any]) -> bool:
        names = {r["name"] for r in t["resources"]}
        return {"router", "nas", "photos"} <= names and sum(
            e["origin"] == "declared" for e in t["relations"]
        ) == 3

    topology = _topology_when(console, ready)
    by_id = {r["id"]: r for r in topology["resources"]}
    declared = sorted(
        (by_id[e["from_id"]]["name"], by_id[e["to_id"]]["name"])
        for e in topology["relations"]
        if e["origin"] == "declared"
    )
    assert declared == [("nas", "router"), ("photos", "nas"), ("photos", "postgres")]
    status = {r["name"]: r["status"] for r in topology["resources"]}
    assert status["router"] == "down"  # closed port
    assert status["nas"] == "unknown"  # no check: nothing assumed

    # Removing the dependency removes the declared relation.
    homelab["resources"][2]["depends_on"] = ["nas"]
    console.put("/api/v1/settings/sources", json={"sources": [homelab]})
    topology = _topology_when(
        console, lambda t: sum(e["origin"] == "declared" for e in t["relations"]) == 2
    )
    assert "postgres" not in {
        by_id.get(e["to_id"], {}).get("name")
        for e in topology["relations"]
        if e["origin"] == "declared"
    }


def test_checks_cut_off_by_the_budget_go_stale_and_run_first_next_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(probe, "SYNC_BUDGET_SECONDS", 0.2)
    rounds = probe.CheckRounds()
    slow: set[str] = set()
    started: list[str] = []
    at = datetime(2026, 1, 1, tzinfo=UTC)

    async def run(name: str) -> StatusObservation:
        started.append(name)
        await asyncio.sleep(1 if name in slow else 0)
        return StatusObservation(name, "tcp", Status.HEALTHY, at, 180)

    async def round_of(*slow_ones: str) -> list[str]:
        slow.clear()
        slow.update(slow_ones)
        started.clear()
        return sorted(
            o.external_id for o in await rounds.run(["a", "b", "c"], lambda n: (n, "tcp"), run)
        )

    async def scenario() -> None:
        assert await round_of("c") == ["a", "b"]  # never checked yet: nothing to report
        assert await round_of() == ["a", "b", "c"]
        assert started[0] == "c"  # left behind last time, so first now
        observed = await rounds.run(["a", "b", "c"], lambda n: (n, "tcp"), run)
        assert len(observed) == 3
        slow.add("a")
        again = {
            o.external_id: o for o in await rounds.run(["a", "b", "c"], lambda n: (n, "tcp"), run)
        }
        assert set(again) == {"a", "b", "c"}  # a's last observation, reported again with its time
        assert again["a"].observed_at == at

    asyncio.run(scenario())
