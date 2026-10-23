"""Servers with an agent over HTTP (ADR 0025): the console's routes, the WebSocket
endpoint, and the real Go agent against a running console and a fake Docker."""

import base64
import json
import os
import shutil
import socket
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from sqlalchemy import select
from starlette.websockets import WebSocketDisconnect

from nexus3d.agents.hub import signed, token_hash
from nexus3d.agents.models import AgentRow
from nexus3d.config import AgentSourceConfig
from nexus3d.db import create_db_engine, create_session_factory, run_migrations, transaction
from nexus3d.domain.clock import SystemClock
from nexus3d.inventory.models import ResourceRow, SourceRow, StatusSampleRow
from nexus3d.main import create_app
from nexus3d.preferences import store
from nexus3d.preferences.store import Preferences
from tests.fake_docker import FakeDocker
from tests.support import make_settings
from tests.test_access import _as, _group, _member

AGENT_DIR = Path(__file__).resolve().parents[2] / "agent"


def _key() -> tuple[Ed25519PrivateKey, str]:
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return key, base64.b64encode(public).decode()


def _enrol(ws: Any, token: str, key: Ed25519PrivateKey, public: str) -> dict[str, Any]:
    nonce = ws.receive_json()["nonce"]
    signature = base64.b64encode(key.sign(signed("", nonce))).decode()
    ws.send_text(
        json.dumps(
            {"v": 1, "type": "enroll", "token": token, "public_key": public, "signature": signature}
        )
    )
    welcome: dict[str, Any] = ws.receive_json()
    return welcome


# --- the console's routes ---


def test_a_server_is_added_enrolled_revoked_and_removed(client: TestClient) -> None:
    added = client.post("/api/v1/agents", json={"name": "pve-01", "zone": "lab"})
    assert added.status_code == 201, added.text
    token = added.json()["token"]
    assert added.json()["server"]["state"] == "waiting"
    assert added.json()["server"]["token_expires_at"]
    assert client.post("/api/v1/agents", json={"name": "pve-01"}).status_code == 409
    assert client.post("/api/v1/agents", json={"name": "demo"}).status_code == 409

    # The token is not stored, the export has the name only.
    exported = client.get("/api/v1/settings/export").text
    assert token not in exported and token_hash(token) not in exported
    assert "kind: agent" in exported and "pve-01" in exported

    key, public = _key()
    with client.websocket_connect("/api/v1/agents/connect") as ws:
        welcome = _enrol(ws, token, key, public)
        assert welcome["type"] == "welcome"
        servers = client.get("/api/v1/agents").json()
        assert [(s["name"], s["state"], s["zone"]) for s in servers] == [
            ("pve-01", "connected", "lab")
        ]
        assert servers[0]["token_expires_at"] is None

        revoked = client.post("/api/v1/agents/pve-01/revoke")
        assert revoked.status_code == 200 and revoked.json()["state"] == "revoked"
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_text()
        assert closed.value.code == 4401

    # A revoked key is refused.
    with client.websocket_connect("/api/v1/agents/connect") as ws:
        nonce = ws.receive_json()["nonce"]
        server = welcome["server"]
        signature = base64.b64encode(key.sign(signed(server, nonce))).decode()
        ws.send_text(
            json.dumps({"v": 1, "type": "hello", "server": server, "signature": signature})
        )
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_text()
        assert closed.value.code == 4401

    # A new token lets the server enrol again, with a new key.
    renewed = client.post("/api/v1/agents/pve-01/token")
    assert renewed.status_code == 200 and renewed.json()["token"] != token
    with client.websocket_connect("/api/v1/agents/connect") as ws:
        assert _enrol(ws, renewed.json()["token"], *_key())["server"] == server

    assert client.delete("/api/v1/agents/pve-01").status_code == 204
    assert client.get("/api/v1/agents").json() == []
    assert "pve-01" not in client.get("/api/v1/settings/export").text
    assert client.post("/api/v1/agents/pve-01/token").status_code == 404
    details = [e["detail"] for e in client.get("/api/v1/audit").json()["items"]]
    assert {
        "server pve-01 added, join token issued",
        "server pve-01 revoked",
        "server pve-01 removed",
    } <= set(details)


def test_only_administrators_manage_servers(client: TestClient) -> None:
    group = _group(client, "home", ["homeserver"])
    _member(client, "otto", "operator", [group])
    _as(client, "otto")
    assert client.get("/api/v1/agents").status_code == 403
    assert client.post("/api/v1/agents", json={"name": "pve-01"}).status_code == 403


def test_browsers_cannot_open_the_agent_endpoint(client: TestClient) -> None:
    with (
        pytest.raises(WebSocketDisconnect) as closed,
        client.websocket_connect(
            "/api/v1/agents/connect", headers={"Origin": "https://evil.example"}
        ) as ws,
    ):
        ws.receive_text()
    assert closed.value.code == 1008


def test_a_join_token_is_good_for_an_hour(client: TestClient) -> None:
    token = client.post("/api/v1/agents", json={"name": "pve-01"}).json()["token"]
    context = client.app.state.context  # type: ignore[attr-defined]
    with transaction(context.session_factory) as session:
        row = session.scalar(select(AgentRow))
        assert row is not None and row.token_expires_at is not None
        row.token_expires_at = context.clock.now()
    with client.websocket_connect("/api/v1/agents/connect") as ws:
        nonce = ws.receive_json()["nonce"]
        key, public = _key()
        signature = base64.b64encode(key.sign(signed("", nonce))).decode()
        ws.send_text(
            json.dumps(
                {
                    "v": 1,
                    "type": "enroll",
                    "token": token,
                    "public_key": public,
                    "signature": signature,
                }
            )
        )
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_text()
        assert closed.value.code == 4401


# --- the real agent ---


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture
def agent_binary(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if shutil.which("go") is None:
        pytest.skip("Go is not installed")
    out = tmp_path_factory.mktemp("agent") / "nexus3d-agent"
    subprocess.run(  # noqa: S603 - fixed arguments, test only
        ["go", "build", "-o", str(out), "./cmd/nexus3d-agent"],  # noqa: S607
        cwd=AGENT_DIR,
        check=True,
        env={**os.environ, "CGO_ENABLED": "0"},
        timeout=300,
    )
    return out


@pytest.fixture
def console(tmp_path: Path) -> Iterator[tuple[str, Any, str]]:
    """A running console with one server waiting for its agent; its URL, its
    session factory and the join token."""
    url = f"sqlite:///{tmp_path / 'console.db'}"
    engine = create_db_engine(url)
    run_migrations(engine)
    factory = create_session_factory(engine)
    token = "join-token-for-the-real-agent"
    now = SystemClock().now()
    with transaction(factory) as session:
        store.save(
            session,
            Preferences(sources=[AgentSourceConfig(kind="agent", name="pve-01", zone="lab")]),
            now,
        )
        session.add(
            AgentRow(
                source="pve-01",
                created_at=now,
                token_hash=token_hash(token),
                token_expires_at=now.replace(year=now.year + 1),
            )
        )
    port = _free_port()
    app = create_app(make_settings(url, demo=False, sync_interval_seconds=3600), SystemClock())
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 20
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{port}", factory, token
    finally:
        server.should_exit = True
        thread.join(10)
        engine.dispose()


def _containers(factory: Any) -> dict[str, str]:
    """Container name -> its state as last read."""
    with factory() as session:
        rows = session.execute(
            select(ResourceRow.name, StatusSampleRow.status)
            .join(SourceRow, SourceRow.id == ResourceRow.source_id)
            .join(StatusSampleRow, StatusSampleRow.resource_id == ResourceRow.id)
            .where(
                SourceRow.name == "pve-01",
                ResourceRow.removed_at.is_(None),
                StatusSampleRow.signal == "state",
            )
        )
        return {name: status.value for name, status in rows}


def _until(check: Any, seconds: float) -> float:
    started = time.monotonic()
    while time.monotonic() - started < seconds:
        if check():
            return time.monotonic() - started
        time.sleep(0.1)
    raise AssertionError(f"not within {seconds} s")


def test_the_real_agent_appears_and_reports_changes(
    agent_binary: Path, console: tuple[str, Any, str], tmp_path: Path
) -> None:
    url, factory, token = console
    docker = FakeDocker(str(tmp_path / "docker.sock"))
    threading.Thread(target=docker.serve_forever, daemon=True).start()
    environment = {
        "PATH": os.environ.get("PATH", ""),
        "NEXUS3D_URL": url,
        "NEXUS3D_JOIN_TOKEN": token,
        "NEXUS3D_AGENT_INSECURE": "1",
        "DOCKER_SOCKET": str(tmp_path / "docker.sock"),
        "NEXUS3D_AGENT_DATA": str(tmp_path / "agent-data"),
    }
    agent = subprocess.Popen(  # noqa: S603 - the binary built above
        [str(agent_binary)], env=environment, stderr=subprocess.PIPE, text=True
    )
    try:
        appeared = _until(lambda: _containers(factory).get("nextcloud") == "healthy", 30)
        assert appeared < 30

        docker.state = "exited"
        docker.changed.set()
        assert _until(lambda: _containers(factory).get("nextcloud") == "down", 5) < 5

        # The key stays on the agent's host; the console has only the public half.
        data = tmp_path / "agent-data"
        assert (data / "agent.key").stat().st_mode & 0o777 == 0o600
        with factory() as session:
            row = session.scalar(select(AgentRow))
            assert row is not None and row.public_key and row.token_hash is None
        # Only reads reached Docker.
        assert docker.requests and all(r.startswith("GET /v1.41/") for r in docker.requests)
    finally:
        agent.terminate()
        agent.wait(10)
        docker.shutdown()
        docker.server_close()
