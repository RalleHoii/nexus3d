"""Docker connector, through a filtering socket proxy (ADR 0004, ADR 0013) or a Nexus3d
agent on the host (ADR 0025).

Read-only in three independent ways:

1. The proxy (e.g. tecnativa/docker-socket-proxy with ``POST=0``) only lets ``GET``
   and ``HEAD`` through, and only for the sections it enables.
2. This client has a single request method, ``_get``; it cannot send anything else.
3. It only uses list, info, network and log endpoints. Container inspect is never
   called, so environment variables (``Config.Env``, often secrets) are never read;
   from the list it keeps no command lines and only the Compose project and service
   labels.

Through an agent, the connector names operations instead of paths; the agent resolves
each to the same GET, and refuses anything else.
"""

import asyncio
import contextlib
import json
import logging
import re
import struct
from collections import deque
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, ClassVar, Protocol

import httpx2

from nexus3d.connectors.base import (
    Connector,
    InventorySnapshot,
    LogEntry,
    RelationRecord,
    ResourceRecord,
    StatusObservation,
)
from nexus3d.connectors.stats import Reading, parse_stats
from nexus3d.domain import AttributeValue, Capability, Load, RelationType, ResourceType, Status
from nexus3d.domain.clock import Clock

log = logging.getLogger(__name__)

API_VERSION = "v1.41"
"""Docker 20.10 and later; pinned so responses keep their shape."""
TIMEOUT_SECONDS = 10.0
MAX_LINE_CHARS = 2000
MAX_PENDING_BYTES = 256 * 1024
"""Largest frame or line kept while parsing; longer ones are skipped."""
KEPT_LABELS = ("com.docker.compose.project", "com.docker.compose.service")
BUILTIN_NETWORKS = frozenset({"bridge", "host", "none"})
HOST_ID = "host"
MAX_MEASURED = 64
"""Running containers whose load is read each sync (through an agent only)."""
MEASURE_SECONDS = 15.0
"""How long one reading of the load may take; what is not in by then waits for the next."""
MEASURE_IN_FLIGHT = 2
"""Stats asked at once, so the agent's other slots stay free for logs and lists."""

_LEVEL = [
    (re.compile(r"\b(panic|fatal|critical|crit|emerg)\b", re.I), "critical"),
    (re.compile(r"\b(error|err|exception|failed)\b", re.I), "error"),
    (re.compile(r"\b(warn|warning)\b", re.I), "warning"),
]


def container_id(name: str) -> str:
    return f"container:{name}"


def network_id(name: str) -> str:
    return f"network:{name}"


def _name(summary: Mapping[str, Any]) -> str:
    names = summary.get("Names") or []
    first = names[0] if names and isinstance(names[0], str) else str(summary.get("Id", ""))[:12]
    return first.lstrip("/")


def container_status(summary: Mapping[str, Any]) -> Status:
    state = str(summary.get("State", ""))
    text = str(summary.get("Status", ""))
    if state == "running":
        if "(unhealthy)" in text:
            return Status.DEGRADED
        return Status.HEALTHY
    if state in ("restarting", "paused"):
        return Status.DEGRADED
    if state in ("exited", "dead", "removing"):
        return Status.DOWN
    return Status.UNKNOWN  # created, or a state this version does not know


def _entry(stream: int, raw: str) -> LogEntry | None:
    stamp, _, message = raw.partition(" ")
    try:
        # RFC 3339 with nanoseconds: cut to microseconds for fromisoformat.
        at = datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", stamp))
    except ValueError:
        return None
    level = next((lv for rx, lv in _LEVEL if rx.search(message)), None)
    return LogEntry(
        at=at.astimezone(UTC),
        level=level or ("warning" if stream == 2 else "info"),
        message=message[:MAX_LINE_CHARS],
    )


class LogStream:
    """Incremental parser for a log response: multiplexed frames, or a raw stream from
    a container with a TTY. Keeps only the newest ``limit`` lines and a bounded
    buffer, so memory does not grow with the response."""

    def __init__(self, limit: int) -> None:
        self._entries: deque[LogEntry] = deque(maxlen=max(1, limit))
        self._buffer = bytearray()
        self._mode: str | None = None

    def _line(self, stream: int, raw: bytes) -> None:
        for text in raw.decode("utf-8", errors="replace").splitlines():
            if entry := _entry(stream, text):
                self._entries.append(entry)

    def feed(self, chunk: bytes) -> None:
        self._buffer += chunk
        if self._mode is None and len(self._buffer) >= 8:
            head = self._buffer[:8]
            self._mode = "mux" if head[0] in (0, 1, 2) and head[1:4] == b"\0\0\0" else "raw"
        if self._mode == "mux":
            while len(self._buffer) >= 8:
                size = struct.unpack(">I", self._buffer[4:8])[0]
                if len(self._buffer) < 8 + size:
                    break
                stream = self._buffer[0]
                payload = bytes(self._buffer[8 : 8 + size])
                del self._buffer[: 8 + size]
                self._line(stream, payload)
        elif self._mode == "raw":
            while (end := self._buffer.find(b"\n")) >= 0:
                self._line(1, bytes(self._buffer[:end]))
                del self._buffer[: end + 1]
        if len(self._buffer) > MAX_PENDING_BYTES:
            self._buffer.clear()  # an oversized frame or line: skip it

    def entries(self) -> list[LogEntry]:
        if self._mode == "raw" and self._buffer:
            self._line(1, bytes(self._buffer))
            self._buffer.clear()
        return sorted(self._entries, key=lambda e: e.at)


def parse_log_lines(data: bytes, limit: int) -> list[LogEntry]:
    stream = LogStream(limit)
    stream.feed(data)
    return stream.entries()


OPERATIONS: dict[str, tuple[str, dict[str, str] | None]] = {
    "ping": ("/_ping", None),
    "host_info": ("/info", None),
    "list_containers": ("/containers/json", {"all": "1"}),
    "list_networks": ("/networks", None),
}
"""The operations without parameters, as paths of the socket proxy's allowlist."""


class DockerOps(Protocol):
    """A Docker daemon reached by operation name (ADR 0025): the agent's list."""

    async def call(
        self, op: str, params: Mapping[str, str | int] | None = None
    ) -> tuple[int, bytes]:
        """The status and body of the operation's GET; raises when it cannot be read."""
        ...

    async def close(self) -> None: ...


class DockerReadError(ConnectionError):
    """Docker answered with an error status (only the status is kept)."""

    def __init__(self, status: int) -> None:
        super().__init__(f"Docker answered {status}")
        self.status = status


class DockerConnector(Connector):
    kind: ClassVar[str] = "docker"
    capabilities: ClassVar[frozenset[Capability]] = frozenset(
        {Capability.SYNC_RESOURCES, Capability.GET_STATUS, Capability.QUERY_LOGS}
    )

    def __init__(
        self,
        url: str | None,
        clock: Clock,
        *,
        zone: str | None = None,
        ttl_seconds: int = 180,
        http_client: httpx2.AsyncClient | None = None,
        ops: DockerOps | None = None,
    ) -> None:
        """``url`` of a socket proxy, or ``ops``: an agent (ADR 0025)."""
        if (url is None) == (ops is None):
            raise ValueError("a socket proxy's URL or an agent, not both")
        self._base = f"{(url or '').rstrip('/')}/{API_VERSION}"
        self._ops = ops
        self._clock = clock
        self._zone = zone
        self._ttl = ttl_seconds
        self._client = None if ops else (http_client or httpx2.AsyncClient(timeout=TIMEOUT_SECONDS))
        self._ids: dict[str, str] = {}
        """Resource external id -> current container id, from the last list."""
        self._subnets: list[str] = []
        """The subnets of the host's Docker networks, from the last sync."""
        self._load: dict[str, Load] = {}
        self._readings: dict[str, Reading] = {}
        self._running: list[tuple[str, str]] | None = None
        """(external id, container id) of the running containers at the last status read;
        None after a failed read."""
        self._measuring: asyncio.Task[None] | None = None
        self._turn = 0
        """Where the next reading starts, so a cut-off reading misses others next time."""
        """Container id -> its last CPU reading, for the CPU in use until the next."""

    async def _get(self, path: str, params: Mapping[str, str] | None = None) -> httpx2.Response:
        """How this connector talks to a socket proxy: GET only (logs use the streaming
        form of the same GET)."""
        response = await self._http().get(f"{self._base}{path}", params=params)
        response.raise_for_status()
        return response

    def _http(self) -> httpx2.AsyncClient:
        if self._client is None:
            raise RuntimeError("this connector reads through an agent")
        return self._client

    async def _call(self, op: str) -> bytes:
        """One operation without parameters, through the agent or the proxy."""
        if self._ops is not None:
            status, body = await self._ops.call(op)
            if not 200 <= status < 300:
                raise DockerReadError(status)
            return body
        path, params = OPERATIONS[op]
        return (await self._get(path, params)).content

    async def _json(self, op: str) -> Any:
        try:
            return json.loads(await self._call(op))
        except (ValueError, RecursionError):
            return None

    async def _containers(self) -> list[Mapping[str, Any]]:
        data = await self._json("list_containers")
        containers: list[Mapping[str, Any]] = (
            [c for c in data if isinstance(c, dict)] if isinstance(data, list) else []
        )
        self._ids = {container_id(_name(c)): str(c.get("Id", "")) for c in containers}
        return containers

    # --- Inventory ---

    async def sync_resources(self) -> InventorySnapshot:
        self._running = None  # until the status says what runs
        info = await self._json("host_info")
        containers = await self._containers()
        networks = await self._json("list_networks")
        host_name = str(info.get("Name") or "docker host") if isinstance(info, dict) else "host"
        resources = [
            ResourceRecord(
                external_id=HOST_ID,
                type=ResourceType.HOST,
                name=host_name,
                zone=self._zone,
                attributes={
                    k: str(info[v])
                    for k, v in (("os", "OperatingSystem"), ("docker", "ServerVersion"))
                    if isinstance(info, dict) and info.get(v)
                },
            )
        ]
        relations: list[RelationRecord] = []
        known_networks: set[str] = set()
        self._subnets = _subnets(networks)
        for n in networks if isinstance(networks, list) else []:
            name = n.get("Name") if isinstance(n, dict) else None
            if isinstance(name, str) and name not in BUILTIN_NETWORKS:
                known_networks.add(name)
                resources.append(
                    ResourceRecord(
                        network_id(name),
                        ResourceType.NETWORK,
                        name,
                        self._zone,
                        {"driver": str(n.get("Driver") or "")},
                    )
                )
                relations.append(RelationRecord(network_id(name), HOST_ID, RelationType.RUNS_ON))
        for c in containers:
            ext = container_id(_name(c))
            resources.append(
                ResourceRecord(
                    external_id=ext,
                    type=ResourceType.CONTAINER,
                    name=_name(c),
                    zone=self._zone,
                    attributes=_attributes(c),
                )
            )
            relations.append(RelationRecord(ext, HOST_ID, RelationType.RUNS_ON))
            settings = c.get("NetworkSettings")
            attached = settings.get("Networks") if isinstance(settings, dict) else None
            for net in attached if isinstance(attached, dict) else {}:
                if net in known_networks:
                    relations.append(RelationRecord(ext, network_id(net), RelationType.MEMBER_OF))
        return InventorySnapshot(resources=resources, relations=relations)

    # --- Status ---

    async def get_status(self) -> Sequence[StatusObservation]:
        self._running = None  # until the list below is read
        now = self._clock.now()
        await self._call("ping")
        observations = [
            StatusObservation(
                HOST_ID, "daemon", Status.HEALTHY, now, self._ttl, "Docker API reachable"
            )
        ]
        containers = await self._containers()
        self._running = [
            (container_id(_name(c)), str(c.get("Id", "")))
            for c in containers
            if c.get("State") == "running"
        ]
        for c in containers:
            observations.append(
                StatusObservation(
                    external_id=container_id(_name(c)),
                    signal="state",
                    status=container_status(c),
                    observed_at=now,
                    ttl_seconds=self._ttl,
                    detail=str(c.get("Status") or c.get("State") or "")[:200],
                )
            )
        return observations

    def load(self) -> Mapping[str, Load]:
        return self._load

    def measure_later(self) -> None:
        """Read the load in the background after a sync, never in the way of the status
        or of single checks; one reading at a time."""
        if self._ops is None:
            return
        if self._measuring is None or self._measuring.done():
            self._measuring = asyncio.create_task(self._measure_safely())

    async def _measure_safely(self) -> None:
        try:
            await self._measure()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("reading the load failed")

    async def _measure(self) -> None:
        """The load of the running containers, through an agent (ADR 0025's one-shot
        stats; the socket proxy's allowlist has no stats)."""
        ops = self._ops
        running = self._running
        if ops is None or not running:
            # Not read (the agent is gone) or nothing runs: nothing to show.
            self._load, self._readings = {}, {}
            return
        start = self._turn % len(running)
        self._turn += 1
        chosen = (running[start:] + running[:start])[:MAX_MEASURED]
        now = self._clock.now()
        slots = asyncio.Semaphore(MEASURE_IN_FLIGHT)

        async def one(ext: str, cid: str) -> tuple[str, str, Load, Reading | None] | None:
            async with slots:
                status, body = await ops.call("container_stats", {"id": cid})
            if not 200 <= status < 300:
                return None
            load, reading = parse_stats(body, self._readings.get(cid), now)
            return ext, cid, load, reading

        tasks = [asyncio.create_task(one(ext, cid)) for ext, cid in chosen]
        try:
            done, _ = await asyncio.wait(tasks, timeout=MEASURE_SECONDS)
        finally:
            # Also when this is cancelled: no call outlives the reading.
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        alive = {ext for ext, _ in running}
        current = {cid for _, cid in running}
        # What was not read this time keeps its last reading until it is too old.
        loads = {ext: load for ext, load in self._load.items() if ext in alive}
        readings = {cid: r for cid, r in self._readings.items() if cid in current}
        for task in done:
            result = None if task.cancelled() or task.exception() else task.result()
            if result is None:
                continue
            ext, cid, load, reading = result
            loads[ext] = load
            if reading is not None:
                readings[cid] = reading
        self._load, self._readings = loads, readings

    async def get_status_of(self, external_id: str) -> Sequence[StatusObservation]:
        return [o for o in await self.get_status() if o.external_id == external_id]

    # --- Logs ---

    async def query_logs(self, external_id: str, since: datetime, limit: int) -> Sequence[LogEntry]:
        return await self._logs(external_id, since, limit)

    async def _logs(
        self, external_id: str, since: datetime, limit: int, *, retried: bool = False
    ) -> list[LogEntry]:
        if external_id not in self._ids:
            await self._containers()
        cid = self._ids.get(external_id)
        if not cid or not re.fullmatch(r"[0-9a-f]{12,64}", cid):
            return []
        since_s, tail = max(0, int(since.timestamp())), max(1, min(limit, 500))
        if self._ops is not None:
            params: dict[str, str | int] = {"id": cid, "since": since_s, "tail": tail}
            status, body = await self._ops.call("container_logs", params)
            if status == 404 and not retried:
                self._ids.pop(external_id, None)
                return await self._logs(external_id, since, limit, retried=True)
            if not 200 <= status < 300:
                raise DockerReadError(status)
            return parse_log_lines(body, limit)
        query = {
            "stdout": "1",
            "stderr": "1",
            "timestamps": "1",
            "since": str(since_s),
            "tail": str(tail),
        }
        url = f"{self._base}/containers/{cid}/logs"
        async with self._http().stream("GET", url, params=query) as response:
            if response.status_code == 404 and not retried:
                # Recreated under the same name since the last list: look it up again.
                self._ids.pop(external_id, None)
                return await self._logs(external_id, since, limit, retried=True)
            response.raise_for_status()
            stream = LogStream(limit)
            async for chunk in response.aiter_bytes():
                stream.feed(chunk)
            return stream.entries()

    async def close(self) -> None:
        if self._measuring is not None:
            self._measuring.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._measuring
        if self._ops is not None:
            await self._ops.close()
        if self._client is not None:
            await self._client.aclose()


LAN_DRIVERS = frozenset({"macvlan", "ipvlan"})
"""Docker networks that are the LAN itself, not a network of Docker's own."""


def _subnets(networks: Any) -> list[str]:
    """The subnets of Docker's own networks (the built-in bridge too), not of networks
    that put containers on the LAN."""
    out: list[str] = []
    for n in networks if isinstance(networks, list) else []:
        if isinstance(n, dict) and n.get("Driver") in LAN_DRIVERS:
            continue
        ipam = n.get("IPAM") if isinstance(n, dict) else None
        configs = ipam.get("Config") if isinstance(ipam, dict) else None
        for c in configs if isinstance(configs, list) else []:
            subnet = c.get("Subnet") if isinstance(c, dict) else None
            if isinstance(subnet, str) and len(subnet) <= 50:
                out.append(subnet)
    return out


def _attributes(c: Mapping[str, Any]) -> dict[str, AttributeValue]:
    attrs: dict[str, AttributeValue] = {}
    if isinstance(c.get("Image"), str):
        attrs["image"] = c["Image"][:200]
    labels = c.get("Labels")
    if isinstance(labels, dict):
        for key in KEPT_LABELS:
            if isinstance(labels.get(key), str):
                attrs[key.rsplit(".", 1)[-1]] = labels[key][:100]
    ports = c.get("Ports")
    published = sorted(
        {
            f"{p['PublicPort']}/{p.get('Type', 'tcp')}"
            for p in (ports if isinstance(ports, list) else [])
            if isinstance(p, dict) and p.get("PublicPort")
        }
    )
    if published:
        attrs["ports"] = ", ".join(published)
    return attrs
