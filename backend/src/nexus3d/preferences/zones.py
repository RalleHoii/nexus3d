"""Zones as objects (ADR 0017): renaming one follows it through every source of the
console, so no resource loses its zone. Sources the console does not manage (the
demo, ``nexus.yaml``) keep the name they declare."""

from collections.abc import Collection

from nexus3d.config import (
    AgentSourceConfig,
    DockerSourceConfig,
    ManualSourceConfig,
    ProbeSourceConfig,
    ProxmoxSourceConfig,
    ZoneConfig,
)
from nexus3d.preferences.store import Preferences


def zone_names(p: Preferences, skip: Collection[str] = ()) -> dict[str, int]:
    """Zone -> number of console entries (resources, websites, sources) naming it."""
    out: dict[str, int] = {}

    def count(zone: str | None) -> None:
        if zone:
            out[zone] = out.get(zone, 0) + 1

    for s in p.sources:
        if s.name in skip:
            continue
        count(s.zone)
        if isinstance(s, ManualSourceConfig):
            for r in s.resources:
                count(r.zone)
        elif isinstance(s, ProbeSourceConfig):
            for e in s.endpoints:
                count(e.zone)
    return out


def move_zone(
    p: Preferences, old: str, new: str | None, skip: Collection[str] = ()
) -> tuple[list[object], int]:
    """The sources with every use of zone ``old`` changed to ``new`` (None: the
    resource falls back to its source's zone), and how many entries changed."""
    changed = 0
    out: list[object] = []

    def swap(zone: str | None) -> str | None:
        nonlocal changed
        if zone != old:
            return zone
        changed += 1
        return new

    for s in p.sources:
        if s.name in skip:
            out.append(s)
            continue
        if isinstance(s, ManualSourceConfig):
            resources = [r.model_copy(update={"zone": swap(r.zone)}) for r in s.resources]
            out.append(s.model_copy(update={"zone": swap(s.zone), "resources": resources}))
        elif isinstance(s, ProbeSourceConfig):
            endpoints = [e.model_copy(update={"zone": swap(e.zone)}) for e in s.endpoints]
            out.append(s.model_copy(update={"zone": swap(s.zone), "endpoints": endpoints}))
        elif isinstance(s, DockerSourceConfig | AgentSourceConfig | ProxmoxSourceConfig):
            out.append(s.model_copy(update={"zone": swap(s.zone)}))
        else:
            out.append(s)
    return out, changed


def rename_zone(
    p: Preferences, old: str, zone: ZoneConfig, skip: Collection[str] = ()
) -> tuple[Preferences, int]:
    """Change zone ``old`` to ``zone`` (also a new name): declared if it was not, child
    zones follow. Returns the settings and how many entries now name the new zone."""
    sources, changed = (
        move_zone(p, old, zone.name, skip) if zone.name != old else (list(p.sources), 0)
    )
    zones: list[ZoneConfig] = []
    found = False
    for z in p.zones:
        if z.name == old:
            zones.append(zone)
            found = True
        elif z.parent == old and zone.name != old:
            zones.append(z.model_copy(update={"parent": zone.name}))
        else:
            zones.append(z)
    if not found:
        zones.append(zone)
    data = {**p.model_dump(), "sources": sources, "zones": zones}
    return Preferences.model_validate(data), changed


def delete_zone(
    p: Preferences, name: str, move_to: str | None, skip: Collection[str] = ()
) -> tuple[Preferences, ZoneConfig | None, int]:
    """Remove the declaration of zone ``name``; with ``move_to``, its entries move
    there first. Child zones move up to its parent."""
    sources, moved = move_zone(p, name, move_to, skip) if move_to else (list(p.sources), 0)
    removed = next((z for z in p.zones if z.name == name), None)
    parent = removed.parent if removed else None
    zones = [
        z.model_copy(update={"parent": parent}) if z.parent == name else z
        for z in p.zones
        if z.name != name
    ]
    data = {**p.model_dump(), "sources": sources, "zones": zones}
    return Preferences.model_validate(data), removed, moved
