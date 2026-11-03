import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from nexus3d.domain import EventKind, IncidentState, MemberRole, Status


class EventView(BaseModel):
    id: uuid.UUID
    at: datetime
    kind: EventKind
    resource_id: uuid.UUID | None
    resource_name: str | None
    incident_id: uuid.UUID | None
    from_status: Status | None
    to_status: Status | None
    detail: str | None
    simulated: bool = Field(description="Created while a fault simulation was active.")


class IncidentMemberView(BaseModel):
    resource_id: uuid.UUID
    resource_name: str
    role: MemberRole
    status: Status
    joined_at: datetime


class IncidentView(BaseModel):
    id: uuid.UUID
    title: str
    state: IncidentState
    severity: Status
    simulated: bool
    opened_at: datetime
    updated_at: datetime
    resolved_at: datetime | None
    suspected_origin_id: uuid.UUID | None = Field(
        description="Most upstream failing member by topology. A heuristic, not a diagnosis."
    )
    member_count: int
    cause: Literal["observer"] | None = Field(
        default=None,
        description="Known without topology: 'observer' when Nexus3d itself could not "
        "reach its targets; its members could not be checked.",
    )


class IncidentDetailView(IncidentView):
    members: list[IncidentMemberView]
    impacted_ids: list[uuid.UUID] = Field(
        description="Healthy-looking resources that depend on a failing member (blast radius)."
    )
    events: list[EventView]
