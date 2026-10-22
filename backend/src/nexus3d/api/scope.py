"""What a user may see (ADR 0020): every answer is filtered here, on the server.

``None`` means everything (admins, groups with all zones). Otherwise a set of
resource ids: the present resources whose zone is in the user's scope.
"""

import uuid

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus3d.api.security import CurrentUser
from nexus3d.config import ManualResource, ManualSourceConfig
from nexus3d.inventory.models import ResourceRow, SourceRow
from nexus3d.inventory.views import RelationView, ResourceDetailView, TopologyView
from nexus3d.preferences.store import Preferences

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


def visible_refs(session: Session, user: CurrentUser, p: Preferences) -> set[str] | None:
    """References (``source/external id``) a user with a scope may see: present
    resources in its area, and entries of the console declared in its area that the
    inventory does not list yet. None: everything."""
    visible = visible_ids(session, user)
    if visible is None:
        return None
    rows = session.execute(
        select(SourceRow.name, ResourceRow.external_id)
        .join(SourceRow, SourceRow.id == ResourceRow.source_id)
        .where(ResourceRow.id.in_(visible))
    )
    refs = {f"{source}/{external}" for source, external in rows}
    for s in p.sources:
        if isinstance(s, ManualSourceConfig):
            refs |= {f"{s.name}/{r.name}" for r in s.resources if user.sees_zone(r.zone or s.zone)}
    return refs


def ref_visible(ref: str, source: str, refs: set[str] | None) -> bool:
    """Whether a reference declared in ``source`` points at something in ``refs``."""
    return refs is None or (ref if "/" in ref else f"{source}/{ref}") in refs


def without_hidden_refs(r: ManualResource, source: str, refs: set[str] | None) -> ManualResource:
    """``r`` with only the references its viewer may see."""
    if refs is None:
        return r

    def keep(values: list[str]) -> list[str]:
        return [v for v in values if ref_visible(v, source, refs)]

    return r.model_copy(
        update={
            "depends_on": keep(r.depends_on),
            "runs_on": r.runs_on if r.runs_on and ref_visible(r.runs_on, source, refs) else None,
            "connects_to": keep(r.connects_to),
            "member_of": keep(r.member_of),
        }
    )


def with_hidden_refs(
    new: ManualResource, old: ManualResource, source: str, refs: set[str] | None
) -> ManualResource:
    """``new`` (as sent by a user who never saw ``old``'s hidden references) with those
    references kept."""
    if refs is None:
        return new

    def merged(sent: list[str], before: list[str]) -> list[str]:
        hidden = [v for v in before if not ref_visible(v, source, refs) and v not in sent]
        return [*sent, *hidden]

    runs_on = new.runs_on
    if runs_on is None and old.runs_on and not ref_visible(old.runs_on, source, refs):
        runs_on = old.runs_on
    return new.model_copy(
        update={
            "depends_on": merged(new.depends_on, old.depends_on),
            "runs_on": runs_on,
            "connects_to": merged(new.connects_to, old.connects_to),
            "member_of": merged(new.member_of, old.member_of),
        }
    )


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
