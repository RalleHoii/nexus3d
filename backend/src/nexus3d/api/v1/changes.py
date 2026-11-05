"""Changes to the console's stored settings, shared by the settings dialog and the
actions in the console views: serialised, validated, audited, then applied (ADR 0015)."""

import asyncio
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus3d.api.context import AppContext
from nexus3d.api.egress import refuse_new_targets
from nexus3d.api.security import CurrentUser, expand_zones
from nexus3d.audit.log import record
from nexus3d.auth.models import GroupRow, MembershipRow
from nexus3d.config import (
    ManualResource,
    ManualSourceConfig,
    ProbeSourceConfig,
)
from nexus3d.db import transaction
from nexus3d.domain import AuditAction, AuditOutcome
from nexus3d.inventory.models import ResourceRow, SourceRow
from nexus3d.preferences import store
from nexus3d.preferences.store import Preferences
from nexus3d.preferences.zones import zone_names


@dataclass(frozen=True, slots=True)
class Changed:
    preferences: Preferences
    detail: str
    """For the audit log; never contains the key."""
    api_key: str | Literal[False] | None = False
    """The key to store; None removes it, False leaves it."""
    also: Callable[[Session], None] | None = None
    """More to write in the same transaction (e.g. zones renamed in groups)."""
    renamed: tuple[str, str] | None = None
    """A zone renamed (old, new): the new name is in the area of whoever had the old."""


def taken_names(context: AppContext) -> set[str]:
    return {"demo"} | {s.name for s in context.pinned.file_sources}


async def apply_change(
    context: AppContext,
    user: CurrentUser,
    change: Callable[[Preferences, str | None], Changed],
    *,
    reconfigure: bool = True,
) -> None:
    """Apply ``change`` to the stored settings and key, audit it, then rebuild what
    depends on them. Changes are serialised, each on the latest stored state."""

    def _save() -> None:
        with store.WRITES, transaction(context.session_factory) as session:
            now = context.clock.now()
            try:
                changed = change(store.load(session), store.api_key(session, context.vault))
                # Changes may be assembled with model_copy, which skips validation: what is
                # stored must read back in full, or the next start would drop a source.
                checked = Preferences.model_validate_json(changed.preferences.model_dump_json())
            except ValidationError as exc:
                message = first_error(exc)
                if user.zones is not None and _names_hidden(session, user.zones, message):
                    # The reason would name what the user cannot see.
                    raise HTTPException(403, AREA) from None
                raise HTTPException(422, message) from None
            except HTTPException as exc:
                if user.zones is not None and exc.status_code == 404:
                    # "No such resource" would tell a scoped user what exists elsewhere.
                    raise HTTPException(403, AREA) from None
                raise
            before = store.load(session)
            refuse_new_targets(context.egress, before, checked)
            if user.zones is not None:
                zones = user.zones
                if changed.renamed and changed.renamed[0] in zones:
                    zones = zones | {changed.renamed[1]}
                guard_area(session, zones, before, checked)
                in_use = zones_in_use(session, before)
            store.save(session, checked, now)
            if changed.also is not None:
                changed.also(session)
            if user.zones is not None:
                session.flush()
                guard_scope(session, user, checked, in_use)
            if changed.api_key is not False:
                store.set_api_key(session, changed.api_key, now, context.vault)
            record(
                session,
                at=now,
                actor=user.username,
                action=AuditAction.SETTINGS_CHANGED,
                outcome=AuditOutcome.SUCCESS,
                detail=changed.detail,
            )

    async with context.writes:
        await asyncio.to_thread(_save)
    if reconfigure:
        await context.reconfigure()


def first_error(exc: ValidationError) -> str:
    errors = exc.errors()
    if not errors:
        return "Invalid settings"
    where = ".".join(str(part) for part in errors[0]["loc"])
    return f"{errors[0]['msg']} ({where})" if where else str(errors[0]["msg"])


# --- the area of a user with a scope (ADR 0020) ---

AREA = "This change would touch resources outside your area"

Entry = tuple[str, str, str]
"""(kind, source, name) of an entry of the console's inventory."""


def _entries(p: Preferences) -> dict[Entry, tuple[object, str | None]]:
    """Every entry with what it is and its effective zone; Docker hosts as a whole."""
    out: dict[Entry, tuple[object, str | None]] = {}
    for s in p.sources:
        if isinstance(s, ManualSourceConfig):
            for r in s.resources:
                out[("manual", s.name, r.name)] = (r, r.zone or s.zone)
        elif isinstance(s, ProbeSourceConfig):
            for e in s.endpoints:
                out[("website", s.name, e.name)] = (e, e.zone or s.zone)
        else:
            out[("source", s.name, "")] = (s, None)  # never in an area: admins only
    return out


def guard_area(
    session: Session, zones: frozenset[str], before: Preferences, after: Preferences
) -> None:
    """A user with a scope changes only entries in its zones, keeps them there, and
    refers only to resources it can see. Checked on the result of every change, so
    no way of changing can reach further (403 otherwise, without names)."""
    old, new = _entries(before), _entries(after)
    changed: list[tuple[Entry, object]] = []
    for key in old.keys() | new.keys():
        was, now = old.get(key), new.get(key)
        if was == now:
            continue
        for side in (was, now):
            if side is not None and (side[1] is None or side[1] not in zones):
                raise HTTPException(403, AREA)
        if now is not None:
            changed.append((key, now[0]))
    _guard_zones(zones, before, after)
    _guard_references(session, zones, old, new, changed)


def _names_hidden(session: Session, zones: frozenset[str], message: str) -> bool:
    """Whether ``message`` names an entry or a zone outside ``zones``."""
    p = store.load(session)
    hidden = {
        name or source for (_, source, name), (_, zone) in _entries(p).items() if zone not in zones
    }
    hidden |= {z for z in zones_in_use(session, p) if z not in zones}
    return any(f"'{name}'" in message or f'"{name}"' in message for name in hidden)


def zones_in_use(session: Session, p: Preferences) -> set[str]:
    """Every zone name that exists: declared, named in the settings, carried by a
    present resource of any source, or listed in a group."""
    names = {z.name for z in p.zones} | set(zone_names(p))
    names |= {
        z
        for z in session.scalars(
            select(ResourceRow.zone).where(
                ResourceRow.removed_at.is_(None), ResourceRow.zone.is_not(None)
            )
        )
        if z
    }
    for zones in session.scalars(select(GroupRow.zones)):
        names |= set(zones)
    return names


def guard_scope(session: Session, user: CurrentUser, after: Preferences, in_use: set[str]) -> None:
    """A change may widen its author's area only by zone names that did not exist
    before (a new child zone, a rename to a new name). Declaring an existing zone
    inside one's own, or renaming onto one, would hand over what is in it."""
    own: set[str] = set()
    for zones in session.scalars(
        select(GroupRow.zones)
        .join(MembershipRow, MembershipRow.group_id == GroupRow.id)
        .where(MembershipRow.user_id == uuid.UUID(user.id))
    ):
        own |= set(zones)
    widened = expand_zones(own, {z.name: z.parent for z in after.zones})
    if any(z in in_use for z in widened - (user.zones or frozenset())):
        raise HTTPException(403, AREA)


def _guard_zones(zones: frozenset[str], before: Preferences, after: Preferences) -> None:
    """Zone objects: only those in the area change; a new one goes inside the area (or
    takes the place of one renamed there); none moves out of it."""
    was = {z.name: z for z in before.zones}
    now = {z.name: z for z in after.zones}
    removed = [n for n in was if n not in now]
    added = [n for n in now if n not in was]
    modified = [n for n in now if n in was and now[n] != was[n]]
    if any(n not in zones for n in removed + modified):
        raise HTTPException(403, AREA)
    for n in modified + added:
        parent = now[n].parent
        old_parent = was[n].parent if n in was else None
        if parent == old_parent and n in was:
            continue  # its place stays, also under a zone outside the area
        if old_parent is not None and old_parent not in zones:
            raise HTTPException(403, AREA)  # taking it out of a zone one does not see
        if parent is not None and parent not in zones and parent not in added:
            raise HTTPException(403, AREA)
        if n in added and n not in zones and parent is None and not removed:
            raise HTTPException(403, AREA)  # a new top-level zone is for administrators


def _guard_references(
    session: Session,
    zones: frozenset[str],
    old: dict[Entry, tuple[object, str | None]],
    new: dict[Entry, tuple[object, str | None]],
    changed: list[tuple[Entry, object]],
) -> None:
    for (kind, source, name), entry in changed:
        if kind != "manual" or not isinstance(entry, ManualResource):
            continue
        before = old.get((kind, source, name))
        known = (
            {ref for _, ref in before[0].relations()}
            if before and isinstance(before[0], ManualResource)
            else set()
        )
        for _type, ref in entry.relations():
            if ref in known:
                continue  # unchanged
            local = ref.removeprefix(f"{source}/")
            if "/" not in local:
                target = new.get(("manual", source, local))
                if target is None or target[1] not in zones:
                    raise HTTPException(403, AREA)
                continue
            to_source, _, to_id = ref.partition("/")
            zone = session.scalar(
                select(ResourceRow.zone)
                .join(SourceRow, SourceRow.id == ResourceRow.source_id)
                .where(
                    SourceRow.name == to_source,
                    ResourceRow.external_id == to_id,
                    ResourceRow.removed_at.is_(None),
                )
            )
            pending = new.get(("manual", to_source, to_id)) or new.get(
                ("website", to_source, to_id.removeprefix("site:"))
            )
            if zone not in zones and (pending is None or pending[1] not in zones):
                raise HTTPException(403, AREA)
