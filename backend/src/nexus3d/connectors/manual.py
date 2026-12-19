"""Resources declared by hand (ADR 0016): routers, NAS, services without an API.

Status comes only from an optional check per resource, an HTTP ``GET`` (status line
only) or a TCP connect that closes at once. Without a check the resource has no
observation and its status stays unknown; nothing is assumed. Relations are not
part of the snapshot: they are declared relations, applied across sources.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import ClassVar, Literal

import httpx2

from nexus3d.connectors.base import (
    Connector,
    InventorySnapshot,
    ResourceRecord,
    StatusObservation,
)
from nexus3d.connectors.probe import (
    CONFIRM_AFTER,
    MAX_PARALLEL,
    TIMEOUT_SECONDS,
    CheckRounds,
    Confirmations,
    http_check,
    probe_client,
    tcp_check,
)
from nexus3d.domain import AttributeValue, Capability, CheckRecord, ResourceType, Status
from nexus3d.domain.clock import Clock
from nexus3d.domain.egress import EgressGuard


@dataclass(frozen=True, slots=True)
class ManualCheck:
    kind: Literal["http", "tcp"]
    url: str = ""
    expect_status: tuple[int | str, ...] = ()
    host: str = ""
    port: int = 0

    def describe(self) -> str:
        if self.kind == "http":
            return f"HTTP {self.url.split('?', 1)[0]}"
        return f"TCP {self.host}:{self.port}"


@dataclass(frozen=True, slots=True)
class ManualEntry:
    name: str
    type: ResourceType
    zone: str | None = None
    attributes: dict[str, AttributeValue] = field(default_factory=dict)
    check: ManualCheck | None = None
    tags: tuple[str, ...] = ()


class ManualConnector(Connector):
    kind: ClassVar[str] = "manual"
    capabilities: ClassVar[frozenset[Capability]] = frozenset(
        {Capability.SYNC_RESOURCES, Capability.GET_STATUS}
    )

    def __init__(
        self,
        entries: Sequence[ManualEntry],
        clock: Clock,
        *,
        ttl_seconds: int = 180,
        http_client: httpx2.AsyncClient | None = None,
        confirm_after: int = CONFIRM_AFTER,
        retry_seconds: float | None = None,
        guard: EgressGuard | None = None,
    ) -> None:
        self._entries = list(entries)
        self._clock = clock
        self._ttl = ttl_seconds
        self._guard = guard
        self._client = http_client or probe_client(guard)
        self._slots = asyncio.Semaphore(MAX_PARALLEL)
        self._rounds = CheckRounds()
        self._confirm = Confirmations(confirm_after, retry_seconds)

    async def sync_resources(self) -> InventorySnapshot:
        resources = []
        for e in self._entries:
            attributes = dict(e.attributes)
            if e.check is not None:
                attributes["check"] = e.check.describe()
            resources.append(
                ResourceRecord(e.name, e.type, e.name, e.zone, attributes, tags=e.tags)
            )
        return InventorySnapshot(resources=resources, relations=[])

    async def get_status(self) -> Sequence[StatusObservation]:
        """Results within the sync budget (see ``CheckRounds``)."""
        checked = [e for e in self._entries if e.check]
        self._confirm.start_round()
        return await self._rounds.run(
            checked, lambda e: (e.name, e.check.kind if e.check else ""), self._run
        )

    async def get_status_of(self, external_id: str) -> Sequence[StatusObservation]:
        return [await self._run(e) for e in self._entries if e.check and e.name == external_id]

    async def _attempt(self, check: ManualCheck, limit: float | None = None) -> tuple[Status, str]:
        seconds = limit or TIMEOUT_SECONDS
        async with self._slots:
            try:
                async with asyncio.timeout(seconds):
                    return await self._check(check)
            except TimeoutError:
                return Status.DOWN, f"no complete answer within {seconds:.0f} s"

    async def _run(self, entry: ManualEntry) -> StatusObservation:
        check = entry.check
        if check is None:  # callers only pass entries with a check
            raise ValueError(f"{entry.name} has no check")
        status, detail, unconfirmed = await self._confirm.check(
            entry.name, check.kind, lambda limit: self._attempt(check, limit), self._clock.now
        )
        return StatusObservation(
            external_id=entry.name,
            signal=check.kind,
            status=status,
            observed_at=self._clock.now(),
            ttl_seconds=self._ttl,
            detail=detail,
            unconfirmed=unconfirmed,
        )

    def recent_checks(self, external_id: str) -> Sequence[CheckRecord]:
        return self._confirm.recent(external_id)

    async def _check(self, check: ManualCheck) -> tuple[Status, str]:
        if check.kind == "http":
            return await http_check(self._client, check.url, check.expect_status)
        return await tcp_check(check.host, check.port, self._guard)

    async def close(self) -> None:
        await self._client.aclose()
