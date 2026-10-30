"""The console's side of the agent protocol (ADR 0025), version 1.

Every connection starts with a fresh challenge. An agent enrols once with a join token
and its public key, and later proves the key by signing the challenge with its server
id. The hub then sends requests (an operation from the fixed list, bounded params) and
matches the answers by id. An agent feeds only its own source.
"""

import asyncio
import base64
import binascii
import contextlib
import hashlib
import json
import logging
import os
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Protocol

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from sqlalchemy import select, update

from nexus3d.agents.models import AgentRow
from nexus3d.audit.log import record
from nexus3d.auth.mfa import claim
from nexus3d.db import SessionFactory, transaction
from nexus3d.domain import AuditAction, AuditOutcome
from nexus3d.domain.clock import Clock

log = logging.getLogger(__name__)

VERSION = 1
MAX_MESSAGE = 4 << 20
"""Bytes of one message, either way."""
OPERATIONS = frozenset(
    {
        "ping",
        "host_info",
        "list_containers",
        "list_networks",
        "container_logs",
        "container_stats",
        "neighbours",
    }
)
"""What the hub may ask; ``neighbours`` only of an agent that offers it (ADR 0027)."""
MAX_OFFERED = 32
IN_FLIGHT = 4
TIMEOUT_SECONDS = 10.0
HANDSHAKE_SECONDS = 10.0
SILENT_SECONDS = 45.0
"""Without any message for this long (heartbeats every 15 s) the link is closed."""
MAX_AGENTS = 200
MAX_HANDSHAKES = 32
"""Connections still proving who they are; more are turned away at once."""
CHANGE_DELAY_SECONDS = 1.0
"""State changes within this time are read with one sync."""
TOKEN_VALID = timedelta(hours=1)
SIGNATURE_PREFIX = "nexus3d-agent-v1\n"

# WebSocket close codes.
REJECTED = 4401
"""Unknown, spent or expired token; unknown or revoked key; bad signature."""
REPLACED = 4409
"""The same server connected again."""
FULL = 1013
TOO_BIG = 1009
PROTOCOL = 1002


class Channel(Protocol):
    """One WebSocket, as the hub uses it."""

    async def send(self, text: str) -> None: ...

    async def receive(self) -> str:
        """The next text message; raises ``ConnectionError`` when the connection ends."""
        ...

    async def close(self, code: int) -> None: ...


class AgentUnavailableError(ConnectionError):
    """The server's agent is not connected or could not answer (a code only)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def signed(server: str, nonce: str) -> bytes:
    return (SIGNATURE_PREFIX + server + "\n" + nonce).encode()


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _verify(public_key: str, signature: Any, message: bytes) -> bool:
    try:
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key, validate=True))
        key.verify(base64.b64decode(str(signature), validate=True), message)
    except (InvalidSignature, ValueError, binascii.Error, TypeError):
        return False
    return True


@dataclass(eq=False)
class Link:
    source: str
    server: uuid.UUID
    version: str
    channel: Channel
    connected_at: datetime
    last_seen_at: datetime
    offers: frozenset[str] = frozenset()
    """The operations the agent said it answers (older agents know fewer)."""
    pending: dict[int, asyncio.Future[dict[str, Any]]] = field(default_factory=dict)
    slots: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(IN_FLIGHT))
    next_id: int = 0


@dataclass(frozen=True, slots=True)
class LinkState:
    connected_at: datetime
    last_seen_at: datetime
    version: str


class AgentHub:
    def __init__(
        self,
        factory: SessionFactory,
        clock: Clock,
        *,
        on_change: Callable[[], Awaitable[object]] | None = None,
    ) -> None:
        self._factory = factory
        self._clock = clock
        self._on_change = on_change
        self._links: dict[str, Link] = {}
        self._handshakes = 0
        self._change: asyncio.Task[None] | None = None
        self._again = False
        self.configured: frozenset[str] = frozenset()
        """Names of the agent sources in the effective configuration."""

    # --- what the console asks ---

    def connected(self) -> list[str]:
        """The sources whose agent is connected now."""
        return sorted(self._links)

    def state(self, source: str) -> LinkState | None:
        link = self._links.get(source)
        if link is None:
            return None
        return LinkState(link.connected_at, link.last_seen_at, link.version)

    def offers(self, source: str, op: str) -> bool:
        """Whether the server's agent is connected and answers ``op``."""
        link = self._links.get(source)
        return link is not None and op in link.offers

    async def disconnect(self, source: str) -> None:
        link = self._links.pop(source, None)
        if link is not None:
            self._fail(link)
            with contextlib.suppress(Exception):
                await link.channel.close(REJECTED)

    async def call(
        self, source: str, op: str, params: Mapping[str, str | int] | None = None
    ) -> tuple[int, bytes]:
        """One operation on the server's Docker; its status and body."""
        if op not in OPERATIONS:
            raise ValueError(f"unknown operation {op!r}")
        link = self._links.get(source)
        if link is None:
            raise AgentUnavailableError("not_connected")
        async with link.slots:
            link.next_id += 1
            request_id = link.next_id
            answer: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
            link.pending[request_id] = answer
            message = {"v": VERSION, "type": "request", "id": request_id, "op": op}
            if params:
                message["params"] = dict(params)
            try:
                await link.channel.send(json.dumps(message))
                response = await asyncio.wait_for(answer, TIMEOUT_SECONDS)
            finally:
                link.pending.pop(request_id, None)
        if error := response.get("error"):
            raise AgentUnavailableError(str(error)[:40])
        status, body = response.get("status"), response.get("body") or ""
        if not isinstance(status, int) or not 100 <= status <= 599 or not isinstance(body, str):
            raise AgentUnavailableError("invalid_answer")
        try:
            return status, base64.b64decode(body, validate=True)
        except (ValueError, binascii.Error):
            raise AgentUnavailableError("invalid_answer") from None

    def transport(self, source: str) -> "AgentTransport":
        return AgentTransport(self, source)

    # --- a connection ---

    async def _first(self, channel: Channel) -> dict[str, Any] | None:
        try:
            text = await asyncio.wait_for(channel.receive(), HANDSHAKE_SECONDS)
            message = json.loads(text) if len(text) <= MAX_MESSAGE else None
        except (TimeoutError, ValueError, RecursionError, ConnectionError):
            return None
        if not isinstance(message, dict) or message.get("v") != VERSION:
            return None
        return message

    def _admit(self, message: dict[str, Any], nonce: str) -> tuple[str, uuid.UUID, str] | None:
        """The source, server id and agent version of a valid enrol or hello."""
        now = self._clock.now()
        version = str(message.get("agent") or "")[:40]
        with transaction(self._factory) as session:
            if message.get("type") == "enroll":
                token, public_key = message.get("token"), message.get("public_key")
                if not isinstance(token, str) or not isinstance(public_key, str):
                    return None
                row = session.scalar(
                    select(AgentRow).where(AgentRow.token_hash == token_hash(token))
                )
                if (
                    row is None
                    or row.token_expires_at is None
                    or row.token_expires_at <= now
                    or row.source not in self.configured
                    or not _verify(public_key, message.get("signature"), signed("", nonce))
                ):
                    return None
                # Spent by a conditional update: of two enrolments with one token at
                # once, only one finds it still there.
                spent = update(AgentRow).where(
                    AgentRow.id == row.id, AgentRow.token_hash == token_hash(token)
                )
                values = {"public_key": public_key, "token_hash": None, "token_expires_at": None}
                if not claim(session, spent.values(**values, enrolled_at=now, revoked_at=None)):
                    return None
                session.refresh(row)
                record(
                    session,
                    at=now,
                    actor="agent",
                    action=AuditAction.AGENT_CHANGED,
                    outcome=AuditOutcome.SUCCESS,
                    detail=f"server {row.source} enrolled",
                )
            elif message.get("type") == "hello":
                try:
                    server = uuid.UUID(str(message.get("server")))
                except ValueError:
                    return None
                row = session.get(AgentRow, server)
                if (
                    row is None
                    or row.public_key is None
                    or row.revoked_at is not None
                    or row.source not in self.configured
                    or not _verify(
                        row.public_key, message.get("signature"), signed(str(server), nonce)
                    )
                ):
                    return None
            else:
                return None
            row.last_seen_at, row.version = now, version or None
            return row.source, row.id, version

    async def serve(self, channel: Channel) -> None:
        """Run one agent connection until it ends."""
        if self._handshakes >= MAX_HANDSHAKES:
            await channel.close(FULL)
            return
        self._handshakes += 1
        try:
            nonce = base64.b64encode(os.urandom(32)).decode()
            await channel.send(json.dumps({"v": VERSION, "type": "challenge", "nonce": nonce}))
            message = await self._first(channel)
            admitted = await asyncio.to_thread(self._admit, message, nonce) if message else None
        finally:
            self._handshakes -= 1
        if admitted is None:
            await channel.close(REJECTED)
            return
        source, server, version = admitted
        if source not in self._links and len(self._links) >= MAX_AGENTS:
            await channel.close(FULL)
            return
        if (old := self._links.get(source)) is not None:
            self._fail(old)
            with contextlib.suppress(Exception):
                await old.channel.close(REPLACED)
        now = self._clock.now()
        offered = message.get("ops") if message else None
        offers = frozenset(
            op
            for op in (offered[:MAX_OFFERED] if isinstance(offered, list) else [])
            if isinstance(op, str) and op in OPERATIONS
        )
        link = Link(source, server, version, channel, now, now, offers)
        self._links[source] = link
        log.info("agent %s connected", source)
        try:
            await channel.send(json.dumps({"v": VERSION, "type": "welcome", "server": str(server)}))
            self._changed()
            with contextlib.suppress(ConnectionError):
                await self._read(link)
        finally:
            if self._links.get(source) is link:
                del self._links[source]
                self._fail(link)
                log.info("agent %s disconnected", source)
                await asyncio.to_thread(self._seen, server, link.last_seen_at)

    async def _read(self, link: Link) -> None:
        while True:
            try:
                text = await asyncio.wait_for(link.channel.receive(), SILENT_SECONDS)
            except TimeoutError:
                await link.channel.close(PROTOCOL)
                return
            if len(text) > MAX_MESSAGE:
                await link.channel.close(TOO_BIG)
                return
            try:
                message = json.loads(text)
            except (ValueError, RecursionError):  # also nested deeper than the parser goes
                continue  # dropped
            if not isinstance(message, dict) or message.get("v") != VERSION:
                continue
            link.last_seen_at = self._clock.now()
            kind = message.get("type")
            if kind == "response" and isinstance(message.get("id"), int):
                answer = link.pending.get(message["id"])
                if answer is not None and not answer.done():
                    answer.set_result(message)
            elif kind == "changed":
                self._changed()

    def _fail(self, link: Link) -> None:
        for answer in link.pending.values():
            if not answer.done():
                answer.set_exception(AgentUnavailableError("disconnected"))

    def _seen(self, server: uuid.UUID, at: datetime) -> None:
        with transaction(self._factory) as session:
            row = session.get(AgentRow, server)
            if row is not None:
                row.last_seen_at = at

    def _changed(self) -> None:
        """Read the inventory again soon; changes close together are read once. A change
        that arrives while a read runs is read once more after it: that read may have
        looked before the change happened."""
        if self._on_change is None:
            return
        if self._change is not None and not self._change.done():
            self._again = True
            return

        async def later() -> None:
            while True:
                await asyncio.sleep(CHANGE_DELAY_SECONDS)
                self._again = False  # what arrived so far, this read covers
                if self._on_change is not None:
                    await self._on_change()
                if not self._again:
                    return

        self._change = asyncio.create_task(later())


class AgentTransport:
    """The Docker connector's way to a server with an agent (``DockerOps``)."""

    def __init__(self, hub: AgentHub, source: str) -> None:
        self._hub = hub
        self._source = source

    async def call(
        self, op: str, params: Mapping[str, str | int] | None = None
    ) -> tuple[int, bytes]:
        return await self._hub.call(self._source, op, params)

    async def close(self) -> None:
        """The link belongs to the hub; nothing to release here."""
