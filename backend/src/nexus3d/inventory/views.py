"""Read models of the inventory, used as API response schemas."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from nexus3d.domain import (
    AttributeValue,
    Capability,
    RelationOrigin,
    RelationType,
    ResourceType,
    Status,
    SyncErrorCode,
)


class SourceView(BaseModel):
    id: uuid.UUID
    name: str
    kind: str
    capabilities: list[Capability]
    last_sync_at: datetime | None
    last_sync_error: SyncErrorCode | None
    last_sync_detail: str | None = None
    """With ``tls``: why, in the TLS library's words (e.g. "certificate rejected: CA cert
    does not include key usage extension"); addresses are left out."""
    resource_count: int = 0
    """Resources it has now (for a user with a scope: those in it). The console leaves a
    source without any out of its lists unless it cannot be read or was never read."""
    managed_by: Literal["console", "file", "server"] = "server"
    """Where the source is configured: ``console`` can be edited in the console,
    ``file`` in ``nexus.yaml``, ``server`` by the installation (e.g. the demo)."""


class SignalView(BaseModel):
    signal: str
    status: Status = Field(description="Current status; `unknown` if the observation is stale.")
    reported_status: Status = Field(description="What the source last reported.")
    stale: bool
    observed_at: datetime
    collected_at: datetime
    ttl_seconds: int
    detail: str | None
    simulated: bool = Field(description="Produced by a fault simulation, not observed.")
    unconfirmed: bool = Field(
        default=False,
        description="A failure not confirmed yet: no incident, alert or history for it.",
    )
    part_id: uuid.UUID | None = Field(
        default=None,
        description="Read from a record shown as part of this resource (a Docker host on "
        "its guest); its failure makes the resource degraded, not down.",
    )


class ResourcePart(BaseModel):
    """Another source's record of the same thing, shown as part of this resource."""

    id: uuid.UUID
    source_id: uuid.UUID
    external_id: str
    type: ResourceType
    name: str


class ResourceView(BaseModel):
    id: uuid.UUID
    source_id: uuid.UUID
    external_id: str
    type: ResourceType
    name: str
    zone: str | None
    attributes: dict[str, AttributeValue]
    tags: list[str] = Field(default_factory=list)
    status: Status = Field(description="Worst current status over all signals.")
    stale: bool = Field(description="True if any signal is stale.")
    simulated: bool = Field(description="True if any current signal is simulated.")
    unconfirmed: bool = Field(
        default=False,
        description="Its status comes from a failure not confirmed yet (ADR 0029 addendum).",
    )
    failing_since: datetime | None = Field(
        default=None, description="Down or degraded since then, by the last evaluation."
    )
    flapping: bool = Field(
        default=False,
        description="Its status changed more than four times in the last 30 minutes.",
    )
    parts: list[ResourcePart] = Field(
        default_factory=list,
        description="Records of other sources shown as this one (a Docker host on its "
        "Proxmox guest).",
    )
    last_seen_at: datetime


class RelationView(BaseModel):
    id: uuid.UUID
    type: RelationType
    origin: RelationOrigin
    from_id: uuid.UUID
    to_id: uuid.UUID


class ResourceDetailView(ResourceView):
    signals: list[SignalView]
    relations_out: list[RelationView] = Field(description="Relations where this is `from`.")
    relations_in: list[RelationView] = Field(description="Relations where this is `to`.")


class TopologyView(BaseModel):
    generated_at: datetime
    resources: list[ResourceView]
    relations: list[RelationView]
    truncated: bool = Field(description="True if the inventory exceeded the topology limit.")
