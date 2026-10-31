"""Docker connector against a mock Docker API (request shape, secrets, parsing)."""

import asyncio
import json
import re
import struct
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx2
import pytest

from nexus3d.connectors.docker import DockerConnector, container_status, parse_log_lines
from nexus3d.domain import RelationType, ResourceType, Status
from nexus3d.domain.clock import FixedClock

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
CID = "a" * 64
SECRET = "hunter2-database-password"
PROXY_CONFIG = Path(__file__).resolve().parents[2] / "deploy/docker-proxy/haproxy.cfg.template"

CONTAINERS = [
    {
        "Id": CID,
        "Names": ["/shop-api"],
        "Image": "shop-api:1.8.2",
        "Command": f"/app --db-password={SECRET}",
        "State": "running",
        "Status": "Up 3 hours (healthy)",
        "Labels": {
            "com.docker.compose.project": "shop",
            "com.docker.compose.service": "api",
            "traefik.http.middlewares.auth.basicauth.users": f"admin:{SECRET}",
        },
        "Ports": [{"PrivatePort": 8080, "PublicPort": 8080, "Type": "tcp"}],
        "NetworkSettings": {"Networks": {"shop_default": {}, "bridge": {}}},
        "Mounts": [{"Source": "/srv/secrets"}],
    },
    {"Id": "b" * 64, "Names": ["/worker"], "State": "exited", "Status": "Exited (1) 2 minutes ago"},
]


def _frame(stream: int, text: str) -> bytes:
    payload = text.encode()
    return bytes([stream, 0, 0, 0]) + struct.pack(">I", len(payload)) + payload


class FakeDocker:
    def __init__(self) -> None:
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/v1.41/_ping":
            return httpx2.Response(200, text="OK")
        if path == "/v1.41/info":
            return httpx2.Response(
                200,
                json={
                    "Name": "homeserver",
                    "ServerVersion": "29.0.0",
                    "OperatingSystem": "Debian GNU/Linux 13",
                },
            )
        if path == "/v1.41/containers/json":
            return httpx2.Response(200, json=CONTAINERS)
        if path == "/v1.41/networks":
            return httpx2.Response(
                200, json=[{"Name": "bridge"}, {"Name": "shop_default", "Driver": "bridge"}]
            )
        if path == f"/v1.41/containers/{CID}/logs":
            body = _frame(1, "2026-01-15T11:58:00.123456789Z listening on :8080\n") + _frame(
                2, "2026-01-15T11:59:00.000000001Z ERROR database connection refused\n"
            )
            return httpx2.Response(200, content=body)
        return httpx2.Response(404, json={"message": "not found"})


def _connector(fake: FakeDocker) -> DockerConnector:
    client = httpx2.AsyncClient(transport=httpx2.MockTransport(fake))
    return DockerConnector(
        "http://socket-proxy:2375", FixedClock(NOW), zone="home", http_client=client
    )


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def test_inventory_and_status_without_secrets() -> None:
    fake = FakeDocker()
    connector = _connector(fake)

    snapshot = _run(connector.sync_resources())
    status = {o.external_id: o for o in _run(connector.get_status())}

    by_id = {r.external_id: r for r in snapshot.resources}
    assert by_id["host"].type is ResourceType.HOST
    assert by_id["host"].name == "homeserver"
    api = by_id["container:shop-api"]
    assert api.type is ResourceType.CONTAINER
    assert dict(api.attributes) == {
        "image": "shop-api:1.8.2",
        "project": "shop",
        "service": "api",
        "ports": "8080/tcp",
    }
    assert "network:bridge" not in by_id
    assert ("container:shop-api", "network:shop_default", RelationType.MEMBER_OF) in {
        (r.from_external_id, r.to_external_id, r.type) for r in snapshot.relations
    }
    stored = [(r.external_id, r.name, r.zone, dict(r.attributes)) for r in snapshot.resources]
    assert SECRET not in json.dumps(stored)

    assert status["container:shop-api"].status is Status.HEALTHY
    assert status["container:worker"].status is Status.DOWN
    assert status["host"].status is Status.HEALTHY

    # Read-only and never the inspect endpoint (environment variables).
    assert {r.method for r in fake.requests} == {"GET"}
    assert not any(r.url.path.endswith(f"{CID}/json") for r in fake.requests)


def test_logs_are_read_and_demultiplexed() -> None:
    fake = FakeDocker()
    connector = _connector(fake)

    entries = _run(connector.query_logs("container:shop-api", NOW.replace(hour=11), 50))

    assert [(e.level, e.message) for e in entries] == [
        ("info", "listening on :8080"),
        ("error", "ERROR database connection refused"),
    ]
    params = fake.requests[-1].url.params
    assert params["tail"] == "50" and params["timestamps"] == "1"
    assert _run(connector.query_logs("container:unknown", NOW, 10)) == []


@pytest.mark.parametrize(
    ("state", "text", "status"),
    [
        ("running", "Up 2 hours", Status.HEALTHY),
        ("running", "Up 2 hours (unhealthy)", Status.DEGRADED),
        ("restarting", "Restarting (1) 5 seconds ago", Status.DEGRADED),
        ("exited", "Exited (0) 1 hour ago", Status.DOWN),
        ("created", "Created", Status.UNKNOWN),
    ],
)
def test_container_status(state: str, text: str, status: Status) -> None:
    assert container_status({"State": state, "Status": text}) is status


def test_raw_stream_from_a_tty_container() -> None:
    raw = b"2026-01-15T11:00:00Z hello from a tty\n"

    assert [e.message for e in parse_log_lines(raw, 10)] == ["hello from a tty"]


def test_a_large_log_response_keeps_the_newest_lines() -> None:
    body = b"".join(
        _frame(
            1, f"2026-01-15T11:{i // 60:02d}:{i % 60:02d}.000000000Z line {i} " + "x" * 2500 + "\n"
        )
        for i in range(500)
    )
    assert len(body) > 1024 * 1024

    entries = parse_log_lines(body, 50)

    assert len(entries) == 50
    assert entries[-1].message.startswith("line 499 ")


def test_logs_of_a_recreated_container_are_found_again() -> None:
    fake = FakeDocker()
    connector = _connector(fake)
    _run(connector.sync_resources())
    connector._ids["container:shop-api"] = "c" * 64  # stale id from an earlier list

    entries = _run(connector.query_logs("container:shop-api", NOW.replace(hour=11), 10))

    assert len(entries) == 2


def test_every_request_passes_the_proxy_allowlist() -> None:
    """The proxy allowlists exact queries (ADR 0014): a changed parameter would be refused."""
    rules = dict(re.findall(r"acl (\w+_q)\s+query -m (?:str|reg) (\S+)", PROXY_CONFIG.read_text()))
    fake = FakeDocker()
    connector = _connector(fake)

    _run(connector.sync_resources())
    _run(connector.get_status())
    _run(connector.query_logs("container:shop-api", NOW.replace(hour=11), 50))

    queries = {r.url.path.rsplit("/", 1)[-1]: r.url.query.decode() for r in fake.requests}
    assert queries["json"] == rules["list_q"]
    assert re.fullmatch(rules["logs_q"].strip("^$"), queries["logs"])
    assert {queries[p] for p in ("_ping", "info", "networks")} == {""}


def test_the_remote_proxy_allows_exactly_the_same_and_only_from_nexus3d() -> None:
    """deploy/remote-docker-proxy: the allowlist of ADR 0014, plus the caller's address
    checked before any of it (homelab feedback)."""
    remote = PROXY_CONFIG.parents[1] / "remote-docker-proxy" / "haproxy.cfg.template"

    def rules(text: str) -> list[str]:
        return [
            line.strip()
            for line in text.splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]

    local, far = rules(PROXY_CONFIG.read_text()), rules(remote.read_text())
    added = [line for line in far if line not in local]
    assert added == ['acl from_nexus src "${NEXUS3D_IP}"', "http-request deny if !from_nexus"]
    assert [line for line in far if line not in added] == local
    first_rule = next(line for line in far if line.startswith("http-request"))
    assert first_rule == "http-request deny if !from_nexus"
    compose = (remote.parent / "docker-compose.yml").read_text()
    ports = re.findall(r'^\s+- "(.+:2375:2375)"', compose, re.MULTILINE)
    assert len(ports) == 1 and ports[0].startswith("${LAN_IP:?")  # the LAN address, not all
    assert "/var/run/docker.sock:/var/run/docker.sock:ro" in compose
