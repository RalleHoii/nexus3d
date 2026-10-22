"""Zones as objects (ADR 0017): list, declare, rename everywhere, delete.

A zone is a name resources share; declaring it adds colour, a description and a
parent zone. Zone names travel in the body or the query, never in the path: they may
contain ``/`` and ``.``.
"""

from collections import Counter
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus3d.api.context import AppContext, ContextDep, SessionDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import OperatorDep, UserDep
from nexus3d.api.v1.changes import Changed, apply_change, first_error, taken_names
from nexus3d.auth.models import GroupRow
from nexus3d.config import ZoneConfig
from nexus3d.inventory.models import ResourceRow, SourceRow
from nexus3d.preferences import store
from nexus3d.preferences.store import Preferences
from nexus3d.preferences.zones import delete_zone, rename_zone, zone_names

router = APIRouter(
    prefix="/zones",
    tags=["zones"],
    responses={**PROBLEM_RESPONSES, 409: PROBLEM_RESPONSES[404]},
)

ZoneName = Annotated[str, Query(min_length=1, max_length=100)]


class ZoneView(BaseModel):
    name: str
    color: str | None
    description: str | None
    parent: str | None
    declared: bool
    """Declared as an object; otherwise only named by resources."""
    resources: int
    """Resources currently in the zone."""
    fixed: list[str]
    """Sources whose resources keep this zone whatever the console does (the demo,
    ``nexus.yaml``): renaming leaves them, deleting the zone keeps it for them."""


class ZoneUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    """The zone's current name."""
    zone: ZoneConfig
    """The zone as it should be, possibly with a new name."""


class ZoneChange(BaseModel):
    zone: ZoneConfig
    moved: int
    """Entries of the console that now name the new zone."""
    kept: list[str]
    """Sources that keep the old name (see ``ZoneView.fixed``)."""


class DeletedZone(BaseModel):
    zone: ZoneConfig | None
    """The declaration that was removed, to undo the deletion."""
    moved: int
    kept: list[str]
    children: list[str] = []
    """Zones that were in it and moved up to its parent."""


def _present(context: AppContext) -> tuple[Counter[str], dict[str, set[str]]]:
    """Resources per zone in the inventory, and the sources outside the console's
    reach that name each zone."""
    with context.session_factory() as session:
        rows = session.execute(
            select(ResourceRow.zone, SourceRow.name)
            .join(SourceRow, SourceRow.id == ResourceRow.source_id)
            .where(ResourceRow.removed_at.is_(None), ResourceRow.zone.is_not(None))
        ).all()
        console = {s.name for s in store.load(session).sources} - taken_names(context)
    counts: Counter[str] = Counter()
    fixed: dict[str, set[str]] = {}
    for zone, source in rows:
        if zone is None:
            continue
        counts[zone] += 1
        if source not in console:
            fixed.setdefault(zone, set()).add(source)
    return counts, fixed


def _views(context: AppContext, p: Preferences) -> list[ZoneView]:
    counts, fixed = _present(context)
    declared = {z.name: z for z in p.zones}
    named = zone_names(p, taken_names(context))
    names = sorted(set(declared) | set(counts) | set(named), key=str.casefold)
    return [
        ZoneView(
            name=n,
            color=declared[n].color if n in declared else None,
            description=declared[n].description if n in declared else None,
            parent=declared[n].parent if n in declared else None,
            declared=n in declared,
            resources=counts.get(n, 0),
            fixed=sorted(fixed.get(n, set())),
        )
        for n in names
    ]


def _known(context: AppContext, p: Preferences, counts: Counter[str]) -> set[str]:
    """Zones that exist: declared, named in the console, or named by present resources."""
    return {z.name for z in p.zones} | set(zone_names(p, taken_names(context))) | set(counts)


def _check_parent(zone: ZoneConfig, known: set[str]) -> None:
    if zone.parent is not None and zone.parent not in known:
        raise HTTPException(422, f"No zone {zone.parent!r} to be part of")


def _with_parent(zones: list[ZoneConfig], zone: ZoneConfig) -> list[ZoneConfig]:
    """A zone named only by resources becomes an object when it gets a child zone."""
    if zone.parent is None or zone.parent in {z.name for z in zones}:
        return zones
    return [*zones, ZoneConfig(name=zone.parent)]


@router.get("", operation_id="listZones")
def list_zones(session: SessionDep, context: ContextDep, user: UserDep) -> list[ZoneView]:
    """Declared zones and zones named by resources, by name; those in the user's area."""
    views = _views(context, store.load(session))
    if user.zones is None:
        return views
    return [
        v.model_copy(
            update={
                "fixed": [],
                "parent": v.parent if v.parent in user.zones else None,
            }
        )
        for v in views
        if v.name in user.zones
    ]


def _rename_in_groups(old: str, new: str | None, *, kept: bool) -> Callable[[Session], None]:
    """Groups follow a zone renamed (or lose one deleted): nobody gains or loses access.
    While resources outside the console keep the old name (``kept``), groups keep it
    too, or their members would lose those resources."""

    def apply(session: Session) -> None:
        for group in session.scalars(select(GroupRow)):
            if old in group.zones:
                zones = list(group.zones) if kept else [z for z in group.zones if z != old]
                if new is not None and new not in zones:
                    zones.append(new)
                group.zones = zones

    return apply


@router.post("", operation_id="addZone", status_code=status.HTTP_201_CREATED)
async def add_zone(body: ZoneConfig, context: ContextDep, user: OperatorDep) -> ZoneConfig:
    def change(p: Preferences, _key: str | None) -> Changed:
        counts, _ = _present(context)
        taken = {z.name for z in p.zones}
        if not user.everything:
            # Declaring a zone that exists elsewhere would place it inside one's area.
            taken |= _known(context, p, counts)
        if body.name in taken:
            raise HTTPException(409, f"Zone {body.name!r} exists already")
        _check_parent(body, _known(context, p, counts))
        zones = [*_with_parent(list(p.zones), body), body]
        return Changed(
            Preferences.model_validate({**p.model_dump(), "zones": zones}),
            f"zone added {body.name}",
        )

    await apply_change(context, user, change, reconfigure=False)
    return body


@router.put("", operation_id="updateZone")
async def update_zone(body: ZoneUpdate, context: ContextDep, user: OperatorDep) -> ZoneChange:
    """Change a zone: colour, description, parent, or its name everywhere in the
    console (resources, websites, sources, child zones)."""
    result: dict[str, int] = {}
    kept: list[str] = []

    def change(p: Preferences, _key: str | None) -> Changed:
        # Counted inside the change, so it sees what the changes before it did.
        counts, fixed = _present(context)
        known = _known(context, p, counts)
        if body.name not in known:
            raise HTTPException(404, f"No zone {body.name!r}")
        zone = body.zone
        old = next((z for z in p.zones if z.name == body.name), None)
        if (
            user.zones is not None
            and old is not None
            and old.parent is not None
            and old.parent not in user.zones
            and zone.parent is None
        ):
            # Its parent is outside the area and was never shown: it stays.
            zone = zone.model_copy(update={"parent": old.parent})
        _check_parent(zone, known)
        if body.zone.name != body.name:
            kept[:] = sorted(fixed.get(body.name, set()))
        new = zone.name
        if new != body.name and new in known:
            raise HTTPException(409, f"Zone {new!r} exists already")
        if zone.parent == body.name:
            raise HTTPException(422, "A zone cannot be part of itself")
        p = p.model_copy(update={"zones": _with_parent(list(p.zones), zone)})
        updated, moved = rename_zone(p, body.name, zone, taken_names(context))
        result["moved"] = moved
        detail = f"zone changed {body.name}" + (
            f" (now {new}, {moved} moved)" if new != body.name else ""
        )
        renamed = new != body.name
        return Changed(
            updated,
            detail,
            also=_rename_in_groups(body.name, new, kept=bool(fixed.get(body.name)))
            if renamed
            else None,
            renamed=(body.name, new) if renamed else None,
        )

    await apply_change(context, user, change, reconfigure=body.zone.name != body.name)
    return ZoneChange(zone=body.zone, moved=result["moved"], kept=kept)


@router.delete("", operation_id="deleteZone")
async def remove_zone(
    context: ContextDep,
    user: OperatorDep,
    name: ZoneName,
    move_to: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
) -> DeletedZone:
    """Delete a zone the console's resources no longer use, or move them to ``move_to``
    first. Resources of the demo or ``nexus.yaml`` keep the name (``kept``)."""
    result: dict[str, DeletedZone] = {}

    def change(p: Preferences, _key: str | None) -> Changed:
        _, fixed = _present(context)
        if move_to == name:
            raise HTTPException(422, "Choose another zone to move the resources to")
        if move_to is not None:
            try:
                ZoneConfig(name=move_to)
            except ValidationError as exc:
                raise HTTPException(422, first_error(exc)) from None
        named = zone_names(p, taken_names(context)).get(name, 0)
        if move_to is None and named:
            raise HTTPException(
                409, f"Zone {name!r} is not empty: choose a zone to move its resources to"
            )
        if name not in {z.name for z in p.zones} and not named:
            raise HTTPException(404, f"No zone {name!r} in the console")
        updated, removed, moved = delete_zone(p, name, move_to, taken_names(context))
        result["value"] = DeletedZone(
            zone=removed,
            moved=moved,
            kept=sorted(fixed.get(name, set())),
            children=sorted(z.name for z in p.zones if z.parent == name),
        )
        detail = f"zone deleted {name}" + (f", {moved} moved to {move_to}" if move_to else "")
        # Groups lose the zone; they do not gain the one its resources moved to.
        return Changed(
            updated, detail, also=_rename_in_groups(name, None, kept=bool(fixed.get(name)))
        )

    await apply_change(context, user, change, reconfigure=move_to is not None)
    return result["value"]
