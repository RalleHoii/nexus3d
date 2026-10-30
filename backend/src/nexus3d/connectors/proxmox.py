"""Proxmox VE through its API with a token (ADR 0031).

Read-only in two independent ways:

1. The token should hold only the role ``PVEAuditor`` (read everything, change
   nothing); the quickstart says how to make one.
2. This client sends only ``GET`` to two fixed paths: the version (to tell "reachable")
   and the cluster's resources (nodes, VMs and containers with status and load, in one
   answer). Nothing from a user or the infrastructure becomes a path.

Everything in the answer is untrusted: only expected fields are taken, typed and
bounded; names are cut and shown as text.
"""

import json
import math
import ssl
from collections.abc import Mapping, Sequence
from typing import Any, ClassVar

import httpx2

from nexus3d.connectors.base import (
    Connector,
    ConnectorDataError,
    InventorySnapshot,
    RelationRecord,
    ResourceRecord,
    StatusObservation,
)
from nexus3d.domain import AttributeValue, Capability, Load, RelationType, ResourceType, Status
from nexus3d.domain.clock import Clock

TIMEOUT_SECONDS = 10.0
MAX_RESOURCES = 2000
MAX_BYTES = 16 * 1024 * 1024
"""Largest answer read; a bigger one fails the sync instead of filling memory."""
MAX_NAME = 100
VERSION = "/api2/json/version"
RESOURCES = "/api2/json/cluster/resources"

_KINDS = {"node": ResourceType.HOST, "qemu": ResourceType.VM, "lxc": ResourceType.CONTAINER}


class ProxmoxAuthError(PermissionError):
    """No token stored, or Proxmox refused it."""


def external_id(item: Mapping[str, Any]) -> str | None:
    kind = item.get("type")
    if kind == "node":
        node = item.get("node")
        return f"node/{node}" if isinstance(node, str) and 0 < len(node) <= MAX_NAME else None
    vmid = item.get("vmid")
    if kind in ("qemu", "lxc") and isinstance(vmid, int) and not isinstance(vmid, bool):
        return f"{kind}/{vmid}"
    return None


def status_of(item: Mapping[str, Any]) -> tuple[Status, str]:
    text = str(item.get("status") or "")[:50]
    if item.get("type") == "node":
        return (
            Status.HEALTHY
            if text == "online"
            else Status.DOWN
            if text == "offline"
            else Status.UNKNOWN
        ), text
    match text:
        case "running":
            return Status.HEALTHY, text
        case "paused" | "suspended":
            return Status.DEGRADED, text
        case "stopped":
            return Status.DOWN, text
    return Status.UNKNOWN, text


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if not math.isfinite(value) or value < 0:  # JSON from Python may carry NaN
        return None
    return float(value)


def load_of(item: Mapping[str, Any], at: Any) -> Load | None:
    """CPU (Proxmox's share of the cores, times the cores) and memory, while running."""
    if item.get("status") not in ("running", "online"):
        return None
    share = _number(item.get("cpu"))
    cores = _number(item.get("maxcpu"))
    memory = _number(item.get("mem"))
    limit = _number(item.get("maxmem"))
    cpus = int(cores) if cores and 0 < cores <= 4096 else None
    return Load(
        at=at,
        cpu=min(share, 1.0) * cpus if share is not None and cpus else None,
        cpus=cpus,
        memory=int(memory) if memory is not None and memory < 2**60 else None,
        memory_limit=int(limit) if limit and limit < 2**60 else None,
    )


class ProxmoxConnector(Connector):
    kind: ClassVar[str] = "proxmox"
    capabilities: ClassVar[frozenset[Capability]] = frozenset(
        {Capability.SYNC_RESOURCES, Capability.GET_STATUS}
    )

    def __init__(
        self,
        url: str,
        token_id: str,
        secret: str | None,
        clock: Clock,
        *,
        zone: str | None = None,
        ca: str | None = None,
        ttl_seconds: int = 180,
        http_client: httpx2.AsyncClient | None = None,
    ) -> None:
        """``secret``: the token's secret (None: not stored yet, every read fails with
        "auth"). ``ca``: the certificate authority in PEM to trust instead of the
        system's. ``http_client`` is for tests."""
        self._base = url.rstrip("/")
        self._token_id = token_id
        self._secret = secret
        self._clock = clock
        self._zone = zone
        self._ttl = ttl_seconds
        verify: ssl.SSLContext | bool = True
        if ca:
            verify = ssl.create_default_context(cadata=ca)
            # Python 3.13 checks certificates by RFC 5280 strictly (VERIFY_X509_STRICT),
            # which refuses Proxmox's own CA (/etc/pve/pve-root-ca.pem): it carries no
            # keyUsage extension. Only for the CA the administrator pasted, that one rule
            # is relaxed; the chain to exactly that CA, expiry and the host name are still
            # checked (ADR 0031). Without a pasted CA the defaults stay as they are.
            verify.verify_flags &= ~ssl.VERIFY_X509_STRICT
        # No proxy or certificate settings from the environment: the token goes only
        # to the address configured, verified as configured.
        self._client = http_client or httpx2.AsyncClient(
            timeout=TIMEOUT_SECONDS, verify=verify, follow_redirects=False, trust_env=False
        )
        self._load: dict[str, Load] = {}

    async def _get(self, path: str) -> Any:
        """The only request this connector makes: GET of a fixed path."""
        if path not in (VERSION, RESOURCES):
            raise ValueError("not a path this connector reads")
        if not self._secret:
            raise ProxmoxAuthError("no token stored for this source")
        async with self._client.stream(
            "GET",
            f"{self._base}{path}",
            headers={"Authorization": f"PVEAPIToken={self._token_id}={self._secret}"},
        ) as response:
            response.raise_for_status()
            chunks: list[bytes] = []
            size = 0
            async for chunk in response.aiter_bytes():
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ConnectorDataError("answer too large")
                chunks.append(chunk)
        try:
            body = json.loads(b"".join(chunks))
        except (ValueError, RecursionError):
            raise ConnectorDataError("not JSON") from None
        if not isinstance(body, dict) or "data" not in body:
            raise ConnectorDataError("not an answer of the Proxmox API")
        return body["data"]

    async def _items(self) -> list[Mapping[str, Any]]:
        data = await self._get(RESOURCES)
        if not isinstance(data, list):
            # An empty cluster is an empty list; anything else is not an answer.
            raise ConnectorDataError("the cluster's resources are not a list")
        out: list[Mapping[str, Any]] = []
        seen: set[str] = set()
        for item in data[:MAX_RESOURCES]:
            if not isinstance(item, dict) or not isinstance(item.get("type"), str):
                continue
            if item["type"] not in _KINDS or item.get("template"):
                continue
            ext = external_id(item)
            if ext is None or ext in seen:
                continue
            seen.add(ext)
            out.append(item)
        return out

    # --- Inventory ---

    async def sync_resources(self) -> InventorySnapshot:
        items = await self._items()
        resources: list[ResourceRecord] = []
        relations: list[RelationRecord] = []
        nodes = {str(i.get("node")) for i in items if i.get("type") == "node"}
        for item in items:
            ext = external_id(item)
            if ext is None:
                continue
            kind = item["type"]
            name = str(item.get("name") or item.get("node") or ext)[:200]
            attributes: dict[str, AttributeValue] = {"proxmox": kind}
            node = item.get("node")
            if isinstance(node, str) and node:
                attributes["node"] = node[:100]
            if isinstance(item.get("vmid"), int):
                attributes["vmid"] = int(item["vmid"])
            resources.append(ResourceRecord(ext, _KINDS[kind], name, self._zone, attributes))
            if kind != "node" and isinstance(node, str) and node in nodes:
                relations.append(RelationRecord(ext, f"node/{node}", RelationType.RUNS_ON))
        return InventorySnapshot(resources=resources, relations=relations)

    # --- Status and load ---

    async def get_status(self) -> Sequence[StatusObservation]:
        now = self._clock.now()
        self._load = {}  # what cannot be read shows no load
        await self._get(VERSION)
        observations: list[StatusObservation] = []
        loads: dict[str, Load] = {}
        for item in await self._items():
            ext = external_id(item)
            if ext is None:
                continue
            status, text = status_of(item)
            observations.append(StatusObservation(ext, "state", status, now, self._ttl, text))
            if (load := load_of(item, now)) is not None:
                loads[ext] = load
        self._load = loads
        return observations

    def load(self) -> Mapping[str, Load]:
        return self._load

    async def close(self) -> None:
        await self._client.aclose()
