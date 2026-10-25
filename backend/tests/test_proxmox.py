"""Proxmox VE through its API with a token (ADR 0031): only GET of two fixed paths,
untrusted answers, the token encrypted and never shown or exported."""

import asyncio
import http.server
import json
import ssl
import threading
from collections.abc import Iterator
from typing import Any

import httpx2
import pytest
import trustme
import yaml
from fastapi.testclient import TestClient
from pydantic import ValidationError

from nexus3d.config import ProxmoxSourceConfig
from nexus3d.connectors import proxmox
from nexus3d.connectors.base import ConnectorDataError
from nexus3d.connectors.proxmox import ProxmoxAuthError, ProxmoxConnector
from nexus3d.domain import RelationType, ResourceType, Status, SyncErrorCode
from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from nexus3d.preferences import store
from nexus3d.preferences.models import SettingRow
from nexus3d.sources import classify_error, file_sources
from nexus3d.vault import Vault
from tests.support import make_settings, sign_in
from tests.test_access import _as, _member

TOKEN_ID = "nexus@pve!read"
PVE = ProxmoxSourceConfig(
    kind="proxmox", name="pve", url="https://pve.example:8006", token_id=TOKEN_ID
)
SECRET = "secret-for-tests-only"

RESOURCES: list[Any] = [
    {"id": "node/pve1", "type": "node", "node": "pve1", "status": "online", "cpu": 0.125,
     "maxcpu": 8, "mem": 8 << 30, "maxmem": 32 << 30},
    {"id": "node/pve2", "type": "node", "node": "pve2", "status": "offline"},
    {"id": "qemu/100", "type": "qemu", "vmid": 100, "name": "web", "node": "pve1",
     "status": "running", "cpu": 0.5, "maxcpu": 2, "mem": 1 << 30, "maxmem": 2 << 30,
     "template": 0},
    {"id": "lxc/101", "type": "lxc", "vmid": 101, "name": "dns", "node": "pve1",
     "status": "stopped", "maxcpu": 1, "maxmem": 512 << 20},
    {"id": "qemu/102", "type": "qemu", "vmid": 102, "name": "backup", "node": "pve2",
     "status": "paused"},
    {"id": "qemu/9000", "type": "qemu", "vmid": 9000, "name": "template", "node": "pve1",
     "status": "stopped", "template": 1},
    {"id": "storage/pve1/local", "type": "storage", "storage": "local", "node": "pve1",
     "status": "available"},
    # Untrusted: odd shapes are left out, never guessed.
    {"type": "qemu", "vmid": True, "name": "bool id", "node": "pve1"},
    {"type": "lxc", "name": "no id"},
    "not an object",
]  # fmt: skip


class Fake:
    """Proxmox's API as the connector sees it."""

    def __init__(self, resources: Any = RESOURCES, status: int = 200) -> None:
        self.resources = resources
        self.status = status
        self.requests: list[httpx2.Request] = []

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.status != 200:
            return httpx2.Response(self.status, json={"data": None})
        if request.url.path == "/api2/json/version":
            return httpx2.Response(200, json={"data": {"version": "9.0"}})
        if request.url.path == "/api2/json/cluster/resources":
            return httpx2.Response(200, json={"data": self.resources})
        return httpx2.Response(404)

    def connector(self, clock: FixedClock, secret: str | None = SECRET) -> ProxmoxConnector:
        client = httpx2.AsyncClient(transport=httpx2.MockTransport(self.handler))
        return ProxmoxConnector(
            "https://pve.example:8006", TOKEN_ID, secret, clock, zone="lab", http_client=client
        )


def test_nodes_vms_and_containers_with_where_they_run(clock: FixedClock) -> None:
    fake = Fake()
    snapshot = asyncio.run(fake.connector(clock).sync_resources())
    by_id = {r.external_id: r for r in snapshot.resources}
    assert set(by_id) == {"node/pve1", "node/pve2", "qemu/100", "lxc/101", "qemu/102"}
    assert by_id["qemu/100"].type is ResourceType.VM and by_id["qemu/100"].name == "web"
    assert by_id["lxc/101"].type is ResourceType.CONTAINER
    assert by_id["node/pve1"].type is ResourceType.HOST and by_id["node/pve1"].zone == "lab"
    assert dict(by_id["qemu/100"].attributes) == {"proxmox": "qemu", "node": "pve1", "vmid": 100}
    assert {(r.from_external_id, r.to_external_id, r.type) for r in snapshot.relations} == {
        ("qemu/100", "node/pve1", RelationType.RUNS_ON),
        ("lxc/101", "node/pve1", RelationType.RUNS_ON),
        ("qemu/102", "node/pve2", RelationType.RUNS_ON),
    }


def test_statuses_and_load(clock: FixedClock) -> None:
    connector = Fake().connector(clock)
    observations = asyncio.run(connector.get_status())
    status = {o.external_id: o.status for o in observations}
    assert status == {
        "node/pve1": Status.HEALTHY,
        "node/pve2": Status.DOWN,
        "qemu/100": Status.HEALTHY,
        "lxc/101": Status.DOWN,
        "qemu/102": Status.DEGRADED,
    }
    load = connector.load()
    assert set(load) == {"node/pve1", "qemu/100"}  # only what runs
    assert load["qemu/100"].cpu == 1.0 and load["qemu/100"].cpus == 2
    assert load["node/pve1"].memory == 8 << 30 and load["node/pve1"].memory_limit == 32 << 30


def test_only_two_fixed_gets_with_the_token(clock: FixedClock) -> None:
    fake = Fake()
    connector = fake.connector(clock)
    asyncio.run(connector.sync_resources())
    asyncio.run(connector.get_status())
    assert {(r.method, r.url.path) for r in fake.requests} == {
        ("GET", "/api2/json/cluster/resources"),
        ("GET", "/api2/json/version"),
    }
    assert all(
        r.headers["authorization"] == f"PVEAPIToken={TOKEN_ID}={SECRET}" for r in fake.requests
    )
    with pytest.raises(ValueError):
        asyncio.run(connector._get("/api2/json/nodes/pve1/qemu/100/status/stop"))


def test_without_a_token_or_with_a_refused_one_the_sync_says_auth(clock: FixedClock) -> None:
    with pytest.raises(ProxmoxAuthError) as missing:
        asyncio.run(Fake().connector(clock, secret=None).sync_resources())
    assert classify_error(missing.value) is SyncErrorCode.AUTH
    with pytest.raises(httpx2.HTTPStatusError) as refused:
        asyncio.run(Fake(status=401).connector(clock).sync_resources())
    assert classify_error(refused.value) is SyncErrorCode.AUTH


def test_entries_that_make_no_sense_are_left_out(clock: FixedClock) -> None:
    odd: list[Any] = [
        1,
        {"type": "node"},
        {"type": ["node"], "node": "x"},  # not a string: left out, not an error
        {"type": "node", "node": "n" * 101},
        {"type": "node", "node": "pve1", "status": "online"},
        {"type": "node", "node": "pve1", "status": "offline"},  # the same twice: once
    ]
    snapshot = asyncio.run(Fake(resources=odd).connector(clock).sync_resources())
    assert [r.external_id for r in snapshot.resources] == ["node/pve1"]


def test_an_answer_that_is_not_the_api_fails_instead_of_emptying_the_inventory(
    clock: FixedClock,
) -> None:
    """Review of ADR 0031: a login page in front of Proxmox answered 200 with HTML and
    every resource was taken as removed."""

    def answer(body: bytes) -> ProxmoxConnector:
        client = httpx2.AsyncClient(
            transport=httpx2.MockTransport(lambda _: httpx2.Response(200, content=body))
        )
        return ProxmoxConnector(
            "https://pve.example:8006", TOKEN_ID, SECRET, clock, http_client=client
        )

    for body in (
        b"<html>sign in</html>",
        b'{"data": {"not": "a list"}}',
        b'{"no": "data"}',
        b"[" * 100_000,
    ):
        with pytest.raises(ConnectorDataError) as failed:
            asyncio.run(answer(body).sync_resources())
        assert classify_error(failed.value) is SyncErrorCode.INVALID_DATA
    assert asyncio.run(answer(b'{"data": []}').sync_resources()).resources == []  # empty is fine


def test_a_huge_answer_is_not_read_into_memory(
    clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(proxmox, "MAX_BYTES", 1000)
    with pytest.raises(ConnectorDataError):
        asyncio.run(
            Fake(resources=[{"type": "node", "node": "x" * 50}] * 100)
            .connector(clock)
            .sync_resources()
        )


def test_numbers_that_are_not_numbers_give_no_load(clock: FixedClock) -> None:
    """Review of ADR 0031: NaN from the API broke the load history of every source."""
    item = {"type": "qemu", "vmid": 7, "node": "pve1", "status": "running", "cpu": float("nan"),
            "maxcpu": 2, "mem": float("inf"), "maxmem": 1 << 30}  # fmt: skip
    body = json.dumps({"data": [RESOURCES[0], item]}).encode()  # Python writes NaN

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, content=body)

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    connector = ProxmoxConnector(
        "https://pve.example:8006", TOKEN_ID, SECRET, clock, http_client=client
    )
    asyncio.run(connector.get_status())
    load = connector.load()["qemu/7"]
    assert load.cpu is None and load.memory is None and load.memory_limit == 1 << 30


def test_the_configuration_is_checked() -> None:
    ok = ProxmoxSourceConfig(
        kind="proxmox", name="pve", url="https://pve.example:8006/", token_id=TOKEN_ID
    )
    assert ok.url == "https://pve.example:8006"
    ca = trustme.CA().cert_pem.bytes().decode()
    assert ProxmoxSourceConfig(
        kind="proxmox", name="pve", url="https://pve.example:8006", token_id=TOKEN_ID, ca=ca
    ).ca
    for bad in (
        {"url": "http://pve.example:8006"},  # the token never over plain HTTP
        {"url": "https://pve.example:8006/api2/json"},
        {"url": "https://user:pass@pve.example:8006"},
        {"token_id": "root"},
        {"token_id": "root@pam!x y"},
        {"ca": "not a certificate"},
        {"ca": "-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----"},
    ):
        with pytest.raises(ValidationError):
            ProxmoxSourceConfig.model_validate(
                {
                    "kind": "proxmox",
                    "name": "pve",
                    "url": "https://pve.example:8006",
                    "token_id": TOKEN_ID,
                    **bad,
                }
            )


# --- TLS: the CA given is trusted, nothing else ---


@pytest.fixture
def https_proxmox() -> Iterator[tuple[str, str]]:
    """A local HTTPS server shaped like Proxmox, with its own CA."""
    ca = trustme.CA()
    cert = ca.issue_cert("127.0.0.1")
    body = json.dumps({"data": RESOURCES[:3]}).encode()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: Any) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    cert.configure_cert(context)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"https://127.0.0.1:{server.server_port}", ca.cert_pem.bytes().decode()
    finally:
        server.shutdown()


def test_the_given_ca_is_trusted_and_no_other(
    clock: FixedClock, https_proxmox: tuple[str, str]
) -> None:
    url, ca = https_proxmox

    async def read(ca_pem: str | None) -> int:
        connector = ProxmoxConnector(url, TOKEN_ID, SECRET, clock, ca=ca_pem)
        try:
            return len((await connector.sync_resources()).resources)
        finally:
            await connector.close()

    assert asyncio.run(read(ca)) == 3
    with pytest.raises(httpx2.ConnectError):
        asyncio.run(read(None))  # the system's CAs do not know it
    with pytest.raises(httpx2.ConnectError):
        asyncio.run(read(trustme.CA().cert_pem.bytes().decode()))  # nor does another CA


# --- in the console ---


@pytest.fixture
def client(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    with TestClient(create_app(make_settings(database_url, demo=False), clock)) as c:
        sign_in(c)
        yield c


def _add(client: TestClient) -> None:
    source = {"kind": "proxmox", "name": "pve", "url": "https://pve.example:8006",
              "token_id": TOKEN_ID}  # fmt: skip
    saved = client.put("/api/v1/settings/sources", json={"sources": [source]})
    assert saved.status_code == 200, saved.text


def test_the_token_is_stored_encrypted_and_never_shown(client: TestClient) -> None:
    _add(client)
    assert client.get("/api/v1/settings").json()["tokens"] == []
    stored = client.put("/api/v1/settings/sources/pve/token", json={"secret": SECRET})
    assert stored.status_code == 200, stored.text
    assert stored.json()["tokens"] == ["pve"]
    assert SECRET not in stored.text
    context = client.app.state.context  # type: ignore[attr-defined]
    with context.session_factory() as session:
        row = session.get(SettingRow, store.SOURCE_TOKEN + "pve")
        assert row is not None and SECRET not in row.value  # sealed
        assert store.source_token(session, context.vault, PVE) == SECRET
    # The source is built with it.
    runtime = client.app.state.wiring._runtime  # type: ignore[attr-defined]
    connector = next(s.connector for s in runtime.sources if s.name == "pve")
    assert isinstance(connector, ProxmoxConnector) and connector._secret == SECRET
    # Never exported; the audit names the change, not the secret.
    export = client.get("/api/v1/settings/export").text
    assert SECRET not in export and yaml.safe_load(export)["sources"][0]["token_id"] == TOKEN_ID
    audit = [i["detail"] for i in client.get("/api/v1/audit").json()["items"]]
    assert "token of source pve stored" in audit and not any(SECRET in (d or "") for d in audit)


def test_tokens_only_for_proxmox_sources_and_only_by_administrators(client: TestClient) -> None:
    assert (
        client.put("/api/v1/settings/sources/pve/token", json={"secret": SECRET}).status_code == 404
    )
    _add(client)
    for bad in ("short", "has spaces in it", "x" * 201):
        assert (
            client.put("/api/v1/settings/sources/pve/token", json={"secret": bad}).status_code
            == 422
        )
    _member(client, "olga", "operator", [])
    _as(client, "olga")
    assert (
        client.put("/api/v1/settings/sources/pve/token", json={"secret": SECRET}).status_code == 403
    )
    assert (
        "tokens" not in client.get("/api/v1/settings").json()
        or not client.get("/api/v1/settings").json()["tokens"]
    )


def test_the_token_goes_with_its_source(client: TestClient) -> None:
    _add(client)
    client.put("/api/v1/settings/sources/pve/token", json={"secret": SECRET})
    assert client.put("/api/v1/settings/sources", json={"sources": []}).status_code == 200
    context = client.app.state.context  # type: ignore[attr-defined]
    with context.session_factory() as session:
        assert session.get(SettingRow, store.SOURCE_TOKEN + "pve") is None


def test_tokens_are_sealed_again_with_a_new_key(client: TestClient) -> None:
    _add(client)
    client.put("/api/v1/settings/sources/pve/token", json={"secret": SECRET})
    context = client.app.state.context  # type: ignore[attr-defined]
    with context.session_factory() as session:
        row = session.get(SettingRow, store.SOURCE_TOKEN + "pve")
        assert row is not None
        row.value = SECRET  # as an older version would have left it: plain
        session.commit()
        assert store.reseal(session, context.vault, context.clock.now()) == 1
        session.commit()
        sealed = session.get(SettingRow, store.SOURCE_TOKEN + "pve")
        assert sealed is not None and SECRET not in sealed.value


def test_the_token_is_never_sent_elsewhere(client: TestClient) -> None:
    """Review of ADR 0031: changing the address kept the token, so it went to the new
    address with the first sync."""
    _add(client)
    client.put("/api/v1/settings/sources/pve/token", json={"secret": SECRET})
    moved = {"kind": "proxmox", "name": "pve", "url": "https://elsewhere.example:8006",
             "token_id": TOKEN_ID}  # fmt: skip
    saved = client.put("/api/v1/settings/sources", json={"sources": [moved]})
    assert saved.json()["tokens"] == []
    runtime = client.app.state.wiring._runtime  # type: ignore[attr-defined]
    connector = next(s.connector for s in runtime.sources if s.name == "pve")
    assert isinstance(connector, ProxmoxConnector) and connector._secret is None
    # Nor through an import, nor kept for a later source of that name.
    _add(client)
    client.put("/api/v1/settings/sources/pve/token", json={"secret": SECRET})
    document = yaml.safe_load(client.get("/api/v1/settings/export").text)
    document["sources"][0]["url"] = "https://elsewhere.example:8006"
    merged = client.post(
        "/api/v1/settings/import", json={"content": yaml.safe_dump(document), "mode": "merge"}
    )
    assert merged.status_code == 200, merged.text
    assert merged.json()["tokens"] == []
    _add(client)
    client.put("/api/v1/settings/sources/pve/token", json={"secret": SECRET})
    empty = client.post(
        "/api/v1/settings/import", json={"content": "version: 1\nsources: []\n", "mode": "replace"}
    )
    assert empty.status_code == 200, empty.text
    _add(client)
    assert client.get("/api/v1/settings").json()["tokens"] == []


def test_viewers_cannot_set_a_token(client: TestClient) -> None:
    _add(client)
    _member(client, "vic", "viewer", [])
    _as(client, "vic")
    assert (
        client.put("/api/v1/settings/sources/pve/token", json={"secret": SECRET}).status_code == 403
    )


def test_tokens_survive_a_key_rotation(session_factory: Any, clock: FixedClock) -> None:
    old, new = Vault(b"o" * 32), Vault(b"n" * 32, old=[b"o" * 32])
    with session_factory() as session:
        store.save(session, store.Preferences(sources=[PVE]), clock.now())
        store.set_source_token(session, PVE, SECRET, clock.now(), old)
        session.commit()
        assert store.reseal(session, new, clock.now()) == 1
        session.commit()
        assert store.source_token(session, new, PVE) == SECRET
        assert store.source_token(session, Vault(b"n" * 32), PVE) == SECRET  # no old key needed


def test_proxmox_is_added_in_the_console_not_in_nexus_yaml(tmp_path: Any) -> None:
    config = tmp_path / "nexus.yaml"
    config.write_text(
        "version: 1\nsources:\n  - kind: proxmox\n    name: pve\n"
        "    url: https://pve.example:8006\n    token_id: nexus@pve!read\n"
    )
    with pytest.raises(ValueError, match="added in the console"):
        file_sources(make_settings("sqlite://", config=config))
