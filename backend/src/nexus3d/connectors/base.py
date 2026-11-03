"""Connector interface.

Connectors are read-only by construction: the interface has no write operations.
They report what they can do through ``capabilities``; anything not listed is
unsupported and must be shown as such.
"""

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import ClassVar

from nexus3d.domain import (
    AttributeValue,
    Capability,
    CheckRecord,
    Load,
    RelationType,
    ResourceType,
    Status,
)


class ConnectorDataError(ValueError):
    """The source answered with something unusable (not what its API returns): the
    sync fails instead of taking it for "nothing there"."""


class CapabilityNotSupportedError(Exception):
    def __init__(self, kind: str, capability: Capability) -> None:
        super().__init__(f"Connector {kind!r} does not support {capability.value!r}")
        self.kind = kind
        self.capability = capability


@dataclass(frozen=True, slots=True)
class ResourceRecord:
    external_id: str
    type: ResourceType
    name: str
    zone: str | None = None
    attributes: Mapping[str, AttributeValue] = field(default_factory=dict)
    """Non-secret descriptive metadata only (never credentials or env vars)."""
    tags: tuple[str, ...] = ()
    """Labels the user gave the resource (ADR 0017)."""


@dataclass(frozen=True, slots=True)
class RelationRecord:
    from_external_id: str
    to_external_id: str
    type: RelationType


@dataclass(frozen=True, slots=True)
class InventorySnapshot:
    resources: Sequence[ResourceRecord]
    relations: Sequence[RelationRecord]
    transient: tuple[str, ...] = ()
    """External-id prefixes of resources that are deleted, not kept as removed, once
    they are no longer reported: devices found on a LAN, which anyone there can
    invent (ADR 0027)."""


@dataclass(frozen=True, slots=True)
class StatusObservation:
    external_id: str
    signal: str
    """What was observed, e.g. ``availability`` or ``backup``."""
    status: Status
    observed_at: datetime
    """When the source observed this (timezone-aware UTC), not when we fetched it."""
    ttl_seconds: int
    """After this long without a fresh observation the status counts as unknown."""
    detail: str | None = None
    simulated: bool = False
    """Produced by a fault simulation (mock connector only), not observed."""
    unconfirmed: bool = False
    """A failure not confirmed yet (ADR 0029 addendum): shown, but no incident, alert
    or history until the check has failed often enough in a row."""


@dataclass(frozen=True, slots=True)
class LogEntry:
    at: datetime
    """Timezone-aware UTC."""
    level: str
    message: str
    """Untrusted text from the infrastructure."""
    simulated: bool = False


class Connector(ABC):
    kind: ClassVar[str]
    capabilities: ClassVar[frozenset[Capability]]

    async def sync_resources(self) -> InventorySnapshot:
        raise CapabilityNotSupportedError(self.kind, Capability.SYNC_RESOURCES)

    async def get_status(self) -> Sequence[StatusObservation]:
        raise CapabilityNotSupportedError(self.kind, Capability.GET_STATUS)

    async def get_status_of(self, external_id: str) -> Sequence[StatusObservation]:
        """Current observations of one resource (live checks of a single resource).
        Connectors that can check one resource cheaply override this."""
        return [o for o in await self.get_status() if o.external_id == external_id]

    async def query_logs(self, external_id: str, since: datetime, limit: int) -> Sequence[LogEntry]:
        """Newest last, at most ``limit`` entries not older than ``since``."""
        raise CapabilityNotSupportedError(self.kind, Capability.QUERY_LOGS)

    def load(self) -> Mapping[str, Load]:
        """The latest load by external id; only connectors whose source reports it
        (ADR 0018)."""
        return {}

    def measure_later(self) -> None:
        """Read the load after a sync, in the background (no-op where none is read)."""
        return None

    def recent_checks(self, external_id: str) -> Sequence[CheckRecord]:
        """The last checks of a resource, newest first; only connectors that check."""
        return []

    @abstractmethod
    async def close(self) -> None:
        """Release connections. Called on shutdown."""
