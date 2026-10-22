"""What a user may see (ADR 0020): every answer is filtered here, on the server.

``None`` means everything (admins, groups with all zones). Otherwise a set of
resource ids: the present resources whose zone is in the user's scope.
"""

import uuid

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus3d.api.security import CurrentUser
from nexus3d.inventory.models import ResourceRow, SourceRow
from nexus3d.inventory.views import RelationView, ResourceDetailView, TopologyView

NIL = uuid.UUID(int=0)
"""Stands for a resource outside the user's area: its id and name are not sent."""
OUTSIDE = "outside your area"


def visible_ids(session: Session, user: CurrentUser) -> set[uuid.UUID] | None:
    if user.zones is None:
        return None
    if not user.zones:
        return set()
    return set(
        session.scalars(
            select(ResourceRow.id).where(
                ResourceRow.removed_at.is_(None), ResourceRow.zone.in_(user.zones)
            )
        )
    )


def visible_sources(session: Session, visible: set[uuid.UUID] | None) -> set[str] | None:
    """Names of sources with at least one visible resource."""
    if visible is None:
        return None
    if not visible:
        return set()
    rows = session.execute(
        select(SourceRow.name)
        .join(ResourceRow, ResourceRow.source_id == SourceRow.id)
        .where(ResourceRow.id.in_(visible))
        .distinct()
    )
    return {name for (name,) in rows}


def topology(view: TopologyView, visible: set[uuid.UUID] | None) -> TopologyView:
    if visible is None:
        return view
    return view.model_copy(
        update={
            "resources": [r for r in view.resources if r.id in visible],
            "relations": [r for r in view.relations if r.from_id in visible and r.to_id in visible],
        }
    )


def _relation(rel: RelationView, visible: set[uuid.UUID]) -> RelationView:
    if rel.from_id in visible and rel.to_id in visible:
        return rel
    return rel.model_copy(
        update={
            "from_id": rel.from_id if rel.from_id in visible else NIL,
            "to_id": rel.to_id if rel.to_id in visible else NIL,
        }
    )


def resource(view: ResourceDetailView, visible: set[uuid.UUID] | None) -> ResourceDetailView:
    """404 outside the area; relations into it keep their type, not the other end."""
    if visible is None:
        return view
    if view.id not in visible:
        raise HTTPException(404, "Resource not found")
    return view.model_copy(
        update={
            "relations_out": [_relation(r, visible) for r in view.relations_out],
            "relations_in": [_relation(r, visible) for r in view.relations_in],
        }
    )


def require_visible(visible: set[uuid.UUID] | None, ids: set[uuid.UUID], what: str) -> None:
    """404 (not 403): outside the area, a resource does not exist for the user."""
    if visible is not None and not ids <= visible:
        raise HTTPException(404, f"{what} not found")
