"""Where Nexus3d connects on someone's word (finding 1 of the test against a real
installation, 2026-11-05: checks to 127.0.0.1:8000, the socket proxy, 169.254.169.254 or
any LAN address made Nexus3d a port scanner from its own position)."""

import asyncio
import ipaddress
import json
import socket
import threading
import time
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient

from nexus3d.alerts import channels as ch
from nexus3d.alerts.models import ChannelKind
from nexus3d.config import ManualSourceConfig
from nexus3d.connectors.manual import ManualCheck, ManualConnector, ManualEntry
from nexus3d.connectors.probe import tcp_check
from nexus3d.domain import ResourceType, Status
from nexus3d.domain.clock import FixedClock
from nexus3d.domain.egress import EgressGuard, EgressPolicy, EgressRefused, parse_networks
from nexus3d.egress import attached_networks, internal_networks
from nexus3d.main import create_app
from nexus3d.net import GuardedTransport
from nexus3d.preferences import store
from tests.support import make_settings, sign_in

NOW = datetime(2026, 11, 5, 12, 0, tzinfo=UTC)
STRICT = EgressPolicy(own_port=8000, own_addresses=frozenset({ipaddress.ip_address("192.0.2.5")}))


def refusal(policy: EgressPolicy, address: str, port: int = 80) -> str | None:
    return policy.refusal(ipaddress.ip_address(address), port)


@pytest.mark.parametrize(
    ("address", "why"),
    [
        ("0.0.0.0", "this network"),  # noqa: S104  (refusing it is the point)
        ("0.1.2.3", "this network"),
        ("::", "unspecified"),
        ("169.254.169.254", "link-local"),
        ("169.254.1.1", "link-local"),
        ("fe80::1", "link-local"),
        ("fd00:ec2::254", "metadata"),
        ("100.100.100.200", "metadata"),
        ("168.63.129.16", "metadata"),
        ("224.0.0.1", "multicast"),
        ("239.255.255.250", "multicast"),
        ("ff02::1", "multicast"),
        ("255.255.255.255", "broadcast"),
        ("240.0.0.1", "reserved"),
        ("::ffff:169.254.169.254", "link-local"),  # IPv4 inside IPv6
        ("64:ff9b::a9fe:a9fe", "link-local"),  # through NAT64
    ],
)
def test_always_refused_whatever_the_settings(address: str, why: str) -> None:
    for policy in (STRICT, EgressPolicy(lan=True, loopback=True)):
        found = refusal(policy, address)
        assert found is not None and why in found, (address, found)


def test_loopback_only_when_allowed_and_never_nexus3d_itself() -> None:
    assert refusal(STRICT, "127.0.0.1") is not None
    assert refusal(STRICT, "::1") is not None
    assert refusal(STRICT, "::ffff:127.0.0.1") is not None
    open_ = EgressPolicy(loopback=True, own_port=8000)
    assert refusal(open_, "127.0.0.1", 22) is None
    assert refusal(open_, "127.0.0.53", 53) is None
    assert refusal(open_, "127.0.0.1", 8000) == "Nexus3d itself"
    assert refusal(STRICT, "192.0.2.5", 8000) == "Nexus3d itself"  # its own address
    assert refusal(STRICT, "192.0.2.5", 443) is None  # the host, another port


def test_private_networks_when_allowed_and_only_those_listed() -> None:
    for address in ("10.1.2.3", "172.16.0.9", "192.168.1.10", "fd12:3456::1", "100.64.1.1"):
        assert refusal(STRICT, address) is None, address
        assert refusal(EgressPolicy(lan=False), address) is not None, address
    listed = EgressPolicy(networks=parse_networks(["192.168.1.0/24"]))
    assert refusal(listed, "192.168.1.10") is None
    found = refusal(listed, "192.168.2.10")
    assert found is not None and "not listed" in found
    assert refusal(listed, "10.0.0.1") is not None
    assert refusal(STRICT, "93.184.216.34") is None  # the internet
    with pytest.raises(ValueError, match="not a private network"):
        parse_networks(["8.8.8.0/24"])
    with pytest.raises(ValueError, match="never checked"):
        parse_networks(["169.254.0.0/16"])


def test_internal_services_and_their_networks() -> None:
    guard = EgressGuard(STRICT)
    assert guard.check_static("socket-proxy", 2375) == "an internal service of Nexus3d"
    assert guard.check_static("SOCKET-PROXY.", 2375) == "an internal service of Nexus3d"
    assert guard.check_static("tailscale", 443) == "an internal service of Nexus3d"
    assert guard.check_static("localhost", 80) is not None
    routes = (
        "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT\n"
        "eth0\t00000000\t010012AC\t0003\t0\t0\t0\t00000000\t0\t0\t0\n"
        "eth0\t000012AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0\n"
        "eth1\t000013AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0\n"
    )
    assert attached_networks(routes) == [
        ipaddress.ip_network("172.18.0.0/16"),
        ipaddress.ip_network("172.19.0.0/16"),
    ]

    def fake(name: str, *_: Any) -> list[Any]:
        if name != "socket-proxy":
            raise socket.gaierror(socket.EAI_NONAME, "unknown")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("172.19.0.2", 0))]

    original = socket.getaddrinfo
    socket.getaddrinfo = fake  # type: ignore[assignment]
    try:
        found = internal_networks(routes)
    finally:
        socket.getaddrinfo = original
    assert found == (ipaddress.ip_network("172.19.0.0/16"),)
    policy = EgressPolicy(internal=found)
    assert refusal(policy, "172.19.0.5") == "a network of Nexus3d's internal services"
    assert refusal(policy, "172.18.0.5") is None


def _resolver(answers: dict[str, list[str]], calls: list[str]) -> Any:
    async def resolve(host: str, _port: int) -> Sequence[str]:
        calls.append(host)
        if host not in answers:
            raise socket.gaierror(socket.EAI_NONAME, "unknown")
        return answers[host]

    return resolve


def test_a_name_that_points_at_this_machine_is_refused() -> None:
    calls: list[str] = []
    guard = EgressGuard(STRICT, _resolver({"evil.example": ["127.0.0.1"]}, calls))
    with pytest.raises(EgressRefused, match=r"resolves to 127\.0\.0\.1, this machine"):
        asyncio.run(guard.resolve("evil.example", 80))
    meta = EgressGuard(STRICT, _resolver({"meta.example": ["169.254.169.254"]}, calls))
    with pytest.raises(EgressRefused, match="link-local"):
        asyncio.run(meta.resolve("meta.example", 80))
    # Two answers: only the allowed one is used.
    mixed = EgressGuard(STRICT, _resolver({"mixed.example": ["127.0.0.1", "192.0.2.10"]}, calls))
    assert asyncio.run(mixed.resolve("mixed.example", 80)) == "192.0.2.10"


SEEN: list[str] = []
"""The ``Host`` headers the test server got."""


class _Echo(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        SEEN.append(self.headers.get("Host", ""))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *_: object) -> None:
        pass


@pytest.fixture
def server() -> Iterator[int]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Echo)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd.server_address[1]
    httpd.shutdown()


def test_the_connection_goes_to_the_address_that_was_checked(server: int) -> None:
    """Resolved once, the address checked, then exactly that address: a second lookup
    (DNS rebinding) cannot move it."""
    calls: list[str] = []
    answers = {"site.example": ["127.0.0.1"]}
    guard = EgressGuard(EgressPolicy(loopback=True), _resolver(answers, calls))

    async def get() -> int:
        async with httpx2.AsyncClient(transport=GuardedTransport(guard)) as client:
            response = await client.get(f"http://site.example:{server}/health")
            return response.status_code

    SEEN.clear()
    assert asyncio.run(get()) == 200
    assert calls == ["site.example"]  # one lookup
    assert [f"site.example:{server}"] == SEEN  # the name kept for the server

    answers["site.example"] = ["169.254.169.254"]  # rebinding to metadata
    with pytest.raises(httpx2.ConnectError, match="link-local"):
        asyncio.run(get())


def test_checks_by_hand_refused_are_misconfigured_not_down(server: int) -> None:
    guard = EgressGuard(STRICT)
    connector = ManualConnector(
        [
            ManualEntry(
                "own",
                ResourceType.DEVICE,
                check=ManualCheck(kind="tcp", host="127.0.0.1", port=server),
            ),
            ManualEntry(
                "meta",
                ResourceType.DEVICE,
                check=ManualCheck(kind="http", url="http://169.254.169.254/latest/meta-data/"),
            ),
        ],
        FixedClock(NOW),
        guard=guard,
        retry_seconds=-1,
    )

    async def run() -> dict[str, tuple[Status, str | None]]:
        try:
            return {o.external_id: (o.status, o.detail) for o in await connector.get_status()}
        finally:
            await connector.close()

    found = asyncio.run(run())
    assert found["own"][0] is Status.MISCONFIGURED and "this machine" in (found["own"][1] or "")
    assert found["meta"][0] is Status.MISCONFIGURED and "link-local" in (found["meta"][1] or "")
    # With this machine allowed, the same check runs.
    allowed = asyncio.run(tcp_check("127.0.0.1", server, EgressGuard(EgressPolicy(loopback=True))))
    assert allowed[0] is Status.HEALTHY


def test_alert_channels_with_their_own_host_are_refused() -> None:
    guard = EgressGuard(STRICT)
    message = ch.Message(subject="x", lines=("x",))

    async def send(kind: ChannelKind, settings: dict[str, Any], secret: str | None) -> str:
        async with httpx2.AsyncClient(transport=GuardedTransport(guard)) as http:
            try:
                await ch.send(kind, settings, secret, message, http, guard)
            except ch.DeliveryError as exc:
                return exc.code
        return "sent"

    mail = {
        "host": "127.0.0.1",
        "port": 25,
        "tls": "none",
        "sender": "a@nexus3d.example",
        "recipients": ["b@nexus3d.example"],
    }
    assert asyncio.run(send(ChannelKind.EMAIL, mail, None)) == "not_allowed"
    assert (
        asyncio.run(send(ChannelKind.NTFY, {"url": "http://169.254.169.254/topic"}, None))
        == "not_allowed"
    )


@pytest.fixture
def client(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    settings = make_settings(database_url, egress_loopback=None)
    with TestClient(create_app(settings, clock)) as c:
        sign_in(c)
        yield c


def _manual(host: str, port: int) -> dict[str, Any]:
    check = {"kind": "tcp", "host": host, "port": port}
    return {
        "kind": "manual",
        "name": "homelab",
        "resources": [{"name": "box", "type": "device", "check": check}],
    }


def test_a_check_refused_by_the_rules_is_not_saved(client: TestClient) -> None:
    for host, port, why in (
        ("169.254.169.254", 80, "link-local"),
        ("127.0.0.1", 22, "this machine"),
        ("socket-proxy", 2375, "internal service"),
    ):
        response = client.put("/api/v1/settings/sources", json={"sources": [_manual(host, port)]})
        assert response.status_code == 422, host
        assert why in response.json()["detail"], response.json()
    assert (
        client.put(
            "/api/v1/settings/sources", json={"sources": [_manual("192.0.2.10", 22)]}
        ).status_code
        == 200
    )
    ai = {
        "provider": "openai-compatible",
        "base_url": "http://169.254.169.254/v1",
        "model": "m",
        "preset": "custom",
    }
    assert client.put("/api/v1/settings/assistant", json=ai).status_code == 422


def _store_unchecked(client: TestClient, sources: list[dict[str, Any]]) -> None:
    """As an older version stored them, before the rules existed."""
    context: Any = client.app.state.context  # type: ignore[attr-defined]
    with context.session_factory() as session:
        stored = store.load(session)
        changed = stored.model_copy(
            update={"sources": [ManualSourceConfig.model_validate(s) for s in sources]}
        )
        store.save(session, changed, context.clock.now())
        session.commit()
    portal = client.portal
    assert portal is not None
    portal.call(context.reconfigure)  # rebuilt and synced, as after a start


def test_an_old_refused_check_opens_no_door_for_new_ones(client: TestClient) -> None:
    """Live test 2026-12-19: checks of 127.0.0.1:8000, socket-proxy:2375 and the metadata
    address stored before the rules let new checks to the same addresses through."""
    old = _manual("169.254.169.254", 80)
    _store_unchecked(client, [old])
    # Unrelated changes still save; the old check stays as it is.
    renamed = {**old, "resources": [*old["resources"], {"name": "nas", "type": "device"}]}
    assert client.put("/api/v1/settings/sources", json={"sources": [renamed]}).status_code == 200
    # Another check to the same address is new and refused.
    second = {"name": "meta", "type": "device", "check": old["resources"][0]["check"]}
    twice = {**old, "resources": [*renamed["resources"], second]}
    refused = client.put("/api/v1/settings/sources", json={"sources": [twice]})
    assert refused.status_code == 422 and "check of meta" in refused.json()["detail"]
    added = client.post(
        "/api/v1/inventory/manual",
        json={"resource": second | {"name": "meta2"}},
    )
    assert added.status_code == 422 and "link-local" in added.json()["detail"]
    # And the old one changed to another refused address is refused as well.
    own = {"kind": "tcp", "host": "127.0.0.1", "port": 8000}
    box = {"name": "box", "type": "device", "check": own}
    moved = {**renamed, "resources": [box, renamed["resources"][1]]}
    assert client.put("/api/v1/settings/sources", json={"sources": [moved]}).status_code == 422


def test_a_refused_check_is_misconfigured_and_not_counted(client: TestClient) -> None:
    _store_unchecked(client, [_manual("169.254.169.254", 80)])
    box: dict[str, Any] = {}
    for _ in range(100):  # the sync after the rebuild runs in the background
        found = [
            r for r in client.get("/api/v1/topology").json()["resources"] if r["name"] == "box"
        ]
        if found and found[0]["status"] != "unknown":
            box = found[0]
            break
        time.sleep(0.05)
    assert box["status"] == "misconfigured"
    detail = client.get(f"/api/v1/resources/{box['id']}").json()
    assert "link-local" in json.dumps(detail)
    assert all("box" not in i["title"] for i in client.get("/api/v1/incidents").json())


def test_administrators_set_the_rules_and_operators_cannot(client: TestClient) -> None:
    view = client.get("/api/v1/settings").json()["egress"]
    assert (view["lan"], view["loopback"], view["networks"]) == (True, False, [])
    changed = client.put(
        "/api/v1/settings/egress",
        json={"lan": True, "loopback": True, "networks": ["192.168.1.0/24"]},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["egress"]["networks"] == ["192.168.1.0/24"]
    assert (
        client.put(
            "/api/v1/settings/sources", json={"sources": [_manual("127.0.0.1", 22)]}
        ).status_code
        == 200
    )
    assert (
        client.put(
            "/api/v1/settings/sources", json={"sources": [_manual("10.0.0.1", 22)]}
        ).status_code
        == 422
    )
    bad = client.put(
        "/api/v1/settings/egress", json={"lan": True, "loopback": False, "networks": ["8.8.8.0/24"]}
    )
    assert bad.status_code == 422


def test_the_operator_can_fix_the_rules(database_url: str, clock: FixedClock) -> None:
    settings = make_settings(database_url, egress_loopback=False, egress_lan=True)
    with TestClient(create_app(settings, clock)) as c:
        sign_in(c)
        view = c.get("/api/v1/settings").json()["egress"]
        assert view["loopback_pinned"] and view["lan_pinned"]
        refused = c.put(
            "/api/v1/settings/egress", json={"lan": True, "loopback": True, "networks": []}
        )
        assert refused.status_code == 409
