"""Docker connector, through a filtering socket proxy (ADR 0004, ADR 0013).

Read-only in three independent ways:

1. The proxy (e.g. tecnativa/docker-socket-proxy with ``POST=0``) only lets ``GET``
   and ``HEAD`` through, and only for the sections it enables.
2. This client has a single request method, ``_get``; it cannot send anything else.
3. It only uses list, info, network and log endpoints. Container inspect is never
   called, so environment variables (``Config.Env``, often secrets) are never read;
   from the list it keeps no command lines and only the Compose project and service
   labels.
"""

import re
import struct
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, ClassVar

import httpx2

from nexus3d.connectors.base import (
    Connector,
    InventorySnapshot,
    LogEntry,
    RelationRecord,
    ResourceRecord,
    StatusObservation,
)
from nexus3d.domain import AttributeValue, Capability, RelationType, ResourceType, Status
from nexus3d.domain.clock import Clock

API_VERSION = "v1.41"
"""Docker 20.10 and later; pinned so responses keep their shape."""
TIMEOUT_SECONDS = 10.0
MAX_LOG_BYTES = 1024 * 1024
KEPT_LABELS = ("com.docker.compose.project", "com.docker.compose.service")
BUILTIN_NETWORKS = frozenset({"bridge", "host", "none"})
HOST_ID = "host"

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


def demultiplex(data: bytes) -> list[tuple[int, bytes]]:
    """Split a Docker log stream into (stream, payload) frames. A container with a TTY
    sends a raw stream instead, returned as a single stdout frame."""
    frames: list[tuple[int, bytes]] = []
    offset = 0
    while offset + 8 <= len(data):
        stream, size = data[offset], struct.unpack(">I", data[offset + 4 : offset + 8])[0]
        if stream not in (0, 1, 2) or data[offset + 1 : offset + 4] != b"\0\0\0":
            return [(1, data)]  # not multiplexed
        frames.append((stream, data[offset + 8 : offset + 8 + size]))
        offset += 8 + size
    if offset < len(data) and not frames:
        return [(1, data)]
    return frames


def parse_log_lines(data: bytes, limit: int) -> list[LogEntry]:
    entries: list[LogEntry] = []
    for stream, payload in demultiplex(data):
        for raw in payload.decode("utf-8", errors="replace").splitlines():
            stamp, _, message = raw.partition(" ")
            try:
                # RFC 3339 with nanoseconds: cut to microseconds for fromisoformat.
                at = datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", stamp))
            except ValueError:
                continue
            level = next((lv for rx, lv in _LEVEL if rx.search(message)), None)
            entries.append(
                LogEntry(
                    at=at.astimezone(UTC),
                    level=level or ("warning" if stream == 2 else "info"),
                    message=message[:2000],
                )
            )
    entries.sort(key=lambda e: e.at)
    return entries[-limit:]


class DockerConnector(Connector):
    kind: ClassVar[str] = "docker"
    capabilities: ClassVar[frozenset[Capability]] = frozenset(
        {Capability.SYNC_RESOURCES, Capability.GET_STATUS, Capability.QUERY_LOGS}
    )

    def __init__(
        self,
        url: str,
        clock: Clock,
        *,
        zone: str | None = None,
        ttl_seconds: int = 180,
        http_client: httpx2.AsyncClient | None = None,
    ) -> None:
        self._base = f"{url.rstrip('/')}/{API_VERSION}"
        self._clock = clock
        self._zone = zone
        self._ttl = ttl_seconds
        self._client = http_client or httpx2.AsyncClient(timeout=TIMEOUT_SECONDS)
        self._ids: dict[str, str] = {}
        """Resource external id -> current container id, from the last list."""

    async def _get(self, path: str, params: Mapping[str, str] | None = None) -> httpx2.Response:
        """The only way this connector talks to Docker."""
        response = await self._client.get(f"{self._base}{path}", params=params)
        response.raise_for_status()
        return response

    async def _json(self, path: str, params: Mapping[str, str] | None = None) -> Any:
        return (await self._get(path, params)).json()

    async def _containers(self) -> list[Mapping[str, Any]]:
        data = await self._json("/containers/json", {"all": "1"})
        containers: list[Mapping[str, Any]] = (
            [c for c in data if isinstance(c, dict)] if isinstance(data, list) else []
        )
        self._ids = {container_id(_name(c)): str(c.get("Id", "")) for c in containers}
        return containers

    # --- Inventory ---

    async def sync_resources(self) -> InventorySnapshot:
        info = await self._json("/info")
        containers = await self._containers()
        networks = await self._json("/networks")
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
        now = self._clock.now()
        await self._get("/_ping")
        observations = [
            StatusObservation(
                HOST_ID, "daemon", Status.HEALTHY, now, self._ttl, "Docker API reachable"
            )
        ]
        for c in await self._containers():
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

    async def get_status_of(self, external_id: str) -> Sequence[StatusObservation]:
        return [o for o in await self.get_status() if o.external_id == external_id]

    # --- Logs ---

    async def query_logs(self, external_id: str, since: datetime, limit: int) -> Sequence[LogEntry]:
        if external_id not in self._ids:
            await self._containers()
        cid = self._ids.get(external_id)
        if not cid or not re.fullmatch(r"[0-9a-f]{12,64}", cid):
            return []
        params = {
            "stdout": "1",
            "stderr": "1",
            "timestamps": "1",
            "since": str(int(since.timestamp())),
            "tail": str(max(1, min(limit, 500))),
        }
        response = await self._get(f"/containers/{cid}/logs", params)
        return parse_log_lines(response.content[-MAX_LOG_BYTES:], limit)

    async def close(self) -> None:
        await self._client.aclose()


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
