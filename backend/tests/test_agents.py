"""The console's side of the agent protocol (ADR 0025), with scripted agents over an
in-memory channel; the HTTP side and the real Go agent are in test_agents_api.py."""

import asyncio
import base64
import json
from collections.abc import Callable, Coroutine
from datetime import timedelta
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from sqlalchemy import select

import nexus3d.agents.hub as hub_module
from nexus3d.agents.hub import (
    REJECTED,
    REPLACED,
    TOO_BIG,
    AgentHub,
    AgentUnavailableError,
    signed,
    token_hash,
)
from nexus3d.agents.models import AgentRow
from nexus3d.audit.models import AuditEventRow
from nexus3d.connectors.docker import DockerConnector
from nexus3d.db import SessionFactory, transaction
from nexus3d.domain import SyncErrorCode
from nexus3d.domain.clock import FixedClock
from nexus3d.sources import classify_error

CID = "0123456789abcdef0123"
DOCKER: dict[str, tuple[int, Any]] = {
    "ping": (200, "OK"),
    "host_info": (200, {"Name": "pve-01", "ServerVersion": "29.0.0"}),
    "list_containers": (
        200,
        [{"Id": CID, "Names": ["/nextcloud"], "State": "running", "Status": "Up 2 hours"}],
    ),
    "list_networks": (200, [{"Name": "bridge"}]),
}


class Pipe:
    """Both ends of one in-memory connection."""

    def __init__(self) -> None:
        self.to_hub: asyncio.Queue[str | None] = asyncio.Queue()
        self.to_agent: asyncio.Queue[str | None] = asyncio.Queue()
        self.closed: int | None = None

    # the hub's end (Channel)
    async def send(self, text: str) -> None:
        await self.to_agent.put(text)

    async def receive(self) -> str:
        text = await self.to_hub.get()
        if text is None:
            raise ConnectionError("closed")
        return text

    async def close(self, code: int) -> None:
        self.closed = code
        await self.to_agent.put(None)


class Agent:
    """A scripted agent that does what the protocol asks, and records it."""

    def __init__(self, answers: dict[str, tuple[int, Any]] | None = None) -> None:
        self.key = Ed25519PrivateKey.generate()
        self.server = ""
        self.answers = DOCKER if answers is None else answers
        self.requests: list[dict[str, Any]] = []
        self.in_flight = 0
        self.most = 0
        self.delay = 0.0

    def public_key(self) -> str:
        raw = self.key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        return base64.b64encode(raw).decode()

    def sign(self, server: str, nonce: str) -> str:
        return base64.b64encode(self.key.sign(signed(server, nonce))).decode()

    async def connect(
        self, pipe: Pipe, join: str | None = None, **override: Any
    ) -> dict[str, Any] | None:
        challenge = json.loads(await pipe.to_agent.get() or "{}")
        nonce = challenge["nonce"]
        if join is not None:
            hello = {
                "v": 1,
                "type": "enroll",
                "token": join,
                "public_key": self.public_key(),
                "signature": self.sign("", nonce),
                "agent": "test",
            }
        else:
            hello = {
                "v": 1,
                "type": "hello",
                "server": self.server,
                "signature": self.sign(self.server, nonce),
                "agent": "test",
            }
        await pipe.to_hub.put(json.dumps({**hello, **override}))
        text = await pipe.to_agent.get()
        if text is None:
            return None
        welcome: dict[str, Any] = json.loads(text)
        self.server = welcome["server"]
        return welcome

    async def answer(self, pipe: Pipe) -> None:
        while (text := await pipe.to_agent.get()) is not None:
            request = json.loads(text)
            asyncio.get_running_loop().create_task(self._one(pipe, request))

    async def _one(self, pipe: Pipe, request: dict[str, Any]) -> None:
        self.requests.append(request)
        self.in_flight += 1
        self.most = max(self.most, self.in_flight)
        await asyncio.sleep(self.delay)
        self.in_flight -= 1
        if request["op"] not in self.answers:
            reply: dict[str, Any] = {"error": "refused"}
        else:
            status, body = self.answers[request["op"]]
            raw = body.encode() if isinstance(body, str) else json.dumps(body).encode()
            reply = {"status": status, "body": base64.b64encode(raw).decode()}
        await pipe.to_hub.put(
            json.dumps({"v": 1, "type": "response", "id": request["id"], **reply})
        )


def _server(
    factory: SessionFactory, clock: FixedClock, name: str = "pve-01", valid: bool = True
) -> str:
    token = f"join-{name}"
    with transaction(factory) as session:
        session.add(
            AgentRow(
                source=name,
                created_at=clock.now(),
                token_hash=token_hash(token),
                token_expires_at=clock.now() + timedelta(hours=1 if valid else -1),
            )
        )
    return token


def run(test: Callable[[], Coroutine[Any, Any, None]]) -> None:
    asyncio.run(test())


def _hub(factory: SessionFactory, clock: FixedClock, **kwargs: Any) -> AgentHub:
    hub = AgentHub(factory, clock, **kwargs)
    hub.configured = frozenset({"pve-01", "nas-01"})
    return hub


# --- identity ---


def test_an_agent_enrols_once_then_signs_in_with_its_key(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    token = _server(session_factory, clock)
    agent = Agent()

    async def test() -> None:
        hub = _hub(session_factory, clock)
        pipe = Pipe()
        serving = asyncio.create_task(hub.serve(pipe))
        welcome = await agent.connect(pipe, token)
        assert welcome is not None and hub.state("pve-01") is not None
        await pipe.to_hub.put(None)
        await serving
        assert hub.state("pve-01") is None

        # The token is spent: a second enrolment, even with the right key, fails.
        again = Pipe()
        serving = asyncio.create_task(hub.serve(again))
        assert await Agent().connect(again, token) is None and again.closed == REJECTED
        await serving

        # The key signs in.
        pipe = Pipe()
        serving = asyncio.create_task(hub.serve(pipe))
        assert await agent.connect(pipe) is not None
        await pipe.to_hub.put(None)
        await serving

    run(test)
    with session_factory() as session:
        row = session.scalar(select(AgentRow))
        assert row is not None and row.public_key == agent.public_key()
        assert row.token_hash is None and row.version == "test"
        details = [a.detail for a in session.scalars(select(AuditEventRow))]
        assert "server pve-01 enrolled" in details


@pytest.mark.parametrize(
    "case", ["expired", "wrong token", "not configured", "bad signature", "other nonce"]
)
def test_enrolment_needs_a_valid_token_and_key(
    session_factory: SessionFactory, clock: FixedClock, case: str
) -> None:
    token = _server(session_factory, clock, valid=case != "expired")
    agent = Agent()

    async def test() -> None:
        hub = _hub(session_factory, clock)
        if case == "not configured":
            hub.configured = frozenset()
        pipe = Pipe()
        serving = asyncio.create_task(hub.serve(pipe))
        override: dict[str, Any] = {}
        if case == "wrong token":
            override["token"] = "join-guessed"
        if case == "bad signature":
            override["signature"] = base64.b64encode(b"x" * 64).decode()
        if case == "other nonce":
            override["signature"] = agent.sign("", base64.b64encode(b"\0" * 32).decode())
        assert await agent.connect(pipe, token, **override) is None
        assert pipe.closed == REJECTED
        await serving

    run(test)


@pytest.mark.parametrize("case", ["revoked", "other key", "replayed signature", "unknown server"])
def test_signing_in_needs_the_registered_key(
    session_factory: SessionFactory, clock: FixedClock, case: str
) -> None:
    token = _server(session_factory, clock)
    agent = Agent()

    async def test() -> None:
        hub = _hub(session_factory, clock)
        pipe = Pipe()
        serving = asyncio.create_task(hub.serve(pipe))
        await agent.connect(pipe, token)
        first_signature = agent.sign(agent.server, "recorded")
        await pipe.to_hub.put(None)
        await serving
        if case == "revoked":
            with transaction(session_factory) as session:
                row = session.scalar(select(AgentRow))
                assert row is not None
                row.public_key, row.revoked_at = None, clock.now()
        override: dict[str, Any] = {}
        signer = agent
        if case == "other key":
            signer = Agent()
            signer.server = agent.server
        if case == "replayed signature":
            override["signature"] = first_signature
        if case == "unknown server":
            override["server"] = "0192f1e2-0000-7e5f-8a9b-0c1d2e3f4a5b"
        pipe = Pipe()
        serving = asyncio.create_task(hub.serve(pipe))
        assert await signer.connect(pipe, **override) is None and pipe.closed == REJECTED
        await serving

    run(test)


def test_the_same_server_connecting_again_replaces_the_old_link(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    token = _server(session_factory, clock)
    agent = Agent()

    async def test() -> None:
        hub = _hub(session_factory, clock)
        first = Pipe()
        serving = asyncio.create_task(hub.serve(first))
        await agent.connect(first, token)
        second = Pipe()
        replacing = asyncio.create_task(hub.serve(second))
        await agent.connect(second)
        assert first.closed == REPLACED and hub.state("pve-01") is not None
        await first.to_hub.put(None)
        await serving
        assert hub.state("pve-01") is not None  # the old link ending leaves the new one
        await second.to_hub.put(None)
        await replacing

    run(test)


# --- reading through the agent ---


async def _connected(
    hub: AgentHub, factory: SessionFactory, clock: FixedClock, agent: Agent, name: str = "pve-01"
) -> tuple[Pipe, asyncio.Task[None], asyncio.Task[None]]:
    token = _server(factory, clock, name)
    pipe = Pipe()
    serving = asyncio.create_task(hub.serve(pipe))
    await agent.connect(pipe, token)
    answering = asyncio.create_task(agent.answer(pipe))
    return pipe, serving, answering


def test_the_docker_connector_reads_through_the_agent(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    agent = Agent()

    async def test() -> None:
        hub = _hub(session_factory, clock)
        pipe, serving, answering = await _connected(hub, session_factory, clock, agent)
        connector = DockerConnector(None, clock, zone="lab", ops=hub.transport("pve-01"))
        snapshot = await connector.sync_resources()
        status = await connector.get_status()
        assert {r.name for r in snapshot.resources} == {"pve-01", "nextcloud"}
        assert {(o.external_id, o.status.value) for o in status} == {
            ("host", "healthy"),
            ("container:nextcloud", "healthy"),
        }
        assert [r["op"] for r in agent.requests] == [
            "host_info",
            "list_containers",
            "list_networks",
            "ping",
            "list_containers",
        ]
        assert all("params" not in r for r in agent.requests)
        await pipe.to_hub.put(None)
        await serving
        answering.cancel()

    run(test)


def test_logs_ask_for_a_bounded_tail_by_container_id(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    line = b"2026-01-15T11:58:00.000000000Z listening :80\n"
    frame = b"\x01\x00\x00\x00" + len(line).to_bytes(4, "big") + line
    agent = Agent({**DOCKER, "container_logs": (200, frame.decode("latin-1"))})

    async def test() -> None:
        hub = _hub(session_factory, clock)
        pipe, serving, answering = await _connected(hub, session_factory, clock, agent)
        connector = DockerConnector(None, clock, ops=hub.transport("pve-01"))
        await connector.sync_resources()
        entries = await connector.query_logs(
            "container:nextcloud", clock.now() - timedelta(hours=1), 9999
        )
        assert [e.message for e in entries] == ["listening :80"]
        (logs,) = [r for r in agent.requests if r["op"] == "container_logs"]
        assert logs["params"] == {
            "id": CID,
            "since": int((clock.now() - timedelta(hours=1)).timestamp()),
            "tail": 500,
        }
        await pipe.to_hub.put(None)
        await serving
        answering.cancel()

    run(test)


def test_each_server_is_read_only_through_its_own_agent(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    pve, nas = Agent(), Agent({**DOCKER, "host_info": (200, {"Name": "nas"})})

    async def test() -> None:
        hub = _hub(session_factory, clock)
        a = await _connected(hub, session_factory, clock, pve, "pve-01")
        b = await _connected(hub, session_factory, clock, nas, "nas-01")
        _, body = await hub.call("nas-01", "host_info")
        assert json.loads(body) == {"Name": "nas"} and not pve.requests
        with pytest.raises(AgentUnavailableError):
            await hub.call("other", "host_info")  # no agent for it
        for pipe, serving, answering in (a, b):
            await pipe.to_hub.put(None)
            await serving
            answering.cancel()

    run(test)


def test_failures_are_codes(
    session_factory: SessionFactory, clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(hub_module, "TIMEOUT_SECONDS", 0.2)
    agent = Agent({"ping": (200, "OK")})

    async def test() -> None:
        hub = _hub(session_factory, clock)
        with pytest.raises(ValueError):
            await hub.call("pve-01", "exec")  # never sent
        pipe, serving, answering = await _connected(hub, session_factory, clock, agent)
        with pytest.raises(AgentUnavailableError) as refused:
            await hub.call("pve-01", "host_info")
        assert refused.value.code == "refused"
        assert classify_error(refused.value) is SyncErrorCode.UNREACHABLE
        answering.cancel()  # the agent stops answering
        with pytest.raises(TimeoutError):
            await hub.call("pve-01", "ping")
        await pipe.to_hub.put(None)
        await serving
        with pytest.raises(AgentUnavailableError):
            await hub.call("pve-01", "ping")

    run(test)


def test_at_most_four_requests_at_once(session_factory: SessionFactory, clock: FixedClock) -> None:
    agent = Agent()
    agent.delay = 0.05

    async def test() -> None:
        hub = _hub(session_factory, clock)
        pipe, serving, answering = await _connected(hub, session_factory, clock, agent)
        await asyncio.gather(*(hub.call("pve-01", "ping") for _ in range(10)))
        assert agent.most == 4 and len(agent.requests) == 10
        await pipe.to_hub.put(None)
        await serving
        answering.cancel()

    run(test)


# --- the link ---


def test_state_changes_are_read_once_soon(
    session_factory: SessionFactory, clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(hub_module, "CHANGE_DELAY_SECONDS", 0.05)
    refreshed: list[int] = []

    async def refresh() -> None:
        refreshed.append(1)

    async def test() -> None:
        hub = _hub(session_factory, clock, on_change=refresh)
        pipe, serving, answering = await _connected(hub, session_factory, clock, Agent())
        await asyncio.sleep(0.1)  # the connection itself is read once
        for _ in range(5):
            await pipe.to_hub.put(json.dumps({"v": 1, "type": "changed"}))
        await asyncio.sleep(0.2)
        assert len(refreshed) == 2
        await pipe.to_hub.put(None)
        await serving
        answering.cancel()

    run(test)


def test_a_change_during_a_read_is_read_again(
    session_factory: SessionFactory, clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A container stopped while the inventory was being read was missed until the next
    regular sync (the real agent's end-to-end test failed now and then)."""
    monkeypatch.setattr(hub_module, "CHANGE_DELAY_SECONDS", 0.05)
    reads: list[int] = []
    reading = asyncio.Event()
    finish = asyncio.Event()

    async def refresh() -> None:
        reads.append(1)
        if len(reads) == 2:  # the read after the connection: a change arrives meanwhile
            reading.set()
            await finish.wait()

    async def test() -> None:
        hub = _hub(session_factory, clock, on_change=refresh)
        pipe, serving, answering = await _connected(hub, session_factory, clock, Agent())
        await asyncio.sleep(0.1)  # the connection itself is read once
        await pipe.to_hub.put(json.dumps({"v": 1, "type": "changed"}))
        await asyncio.wait_for(reading.wait(), 1)
        await pipe.to_hub.put(json.dumps({"v": 1, "type": "changed"}))  # during the read
        await asyncio.sleep(0.05)
        finish.set()
        await asyncio.sleep(0.2)
        assert len(reads) == 3
        await pipe.to_hub.put(None)
        await serving
        answering.cancel()

    run(test)


def test_a_silent_or_oversized_link_is_closed(
    session_factory: SessionFactory, clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(hub_module, "SILENT_SECONDS", 0.1)

    async def test() -> None:
        hub = _hub(session_factory, clock)
        pipe, serving, _ = await _connected(hub, session_factory, clock, Agent(), "pve-01")
        await serving  # nothing arrives
        assert hub.state("pve-01") is None

        monkeypatch.setattr(hub_module, "SILENT_SECONDS", 5)
        pipe, serving, _ = await _connected(hub, session_factory, clock, Agent(), "nas-01")
        await pipe.to_hub.put("x" * (hub_module.MAX_MESSAGE + 1))
        await serving
        assert pipe.closed == TOO_BIG

    run(test)


def test_revoking_disconnects_at_once(session_factory: SessionFactory, clock: FixedClock) -> None:
    async def test() -> None:
        hub = _hub(session_factory, clock)
        pipe, serving, answering = await _connected(hub, session_factory, clock, Agent())
        await hub.disconnect("pve-01")
        assert pipe.closed == REJECTED and hub.state("pve-01") is None
        await pipe.to_hub.put(None)
        await serving
        answering.cancel()

    run(test)
