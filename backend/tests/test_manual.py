"""Resources declared by hand, their checks and declared relations (ADR 0016)."""

import asyncio
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from nexus3d.config import NexusConfig, parse_document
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
        ([{"name": "a/b", "type": "host"}], "pattern"),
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
        ("[" * 20 + "]" * 20, "deeper"),
        ("!!python/object/apply:os.system [x]", "constructor"),
        ("x" * (1024 * 1024 + 1), "larger"),
        ("a: [1, 2", "expected"),
    ],
)
def test_untrusted_documents_are_refused(text: str, reason: str) -> None:
    with pytest.raises(ValueError, match=reason):
        parse_document(text)


# --- through the console ---


@pytest.fixture
def console(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    settings = Settings.model_validate(
        {"database_url": database_url, "sync_interval_seconds": 3600, "setup_token": SETUP_TOKEN}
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
