"""Refusing a target the egress rules never allow when it is saved (finding 1 of
2026-11-05), so it is said at once instead of showing as "not checked" later. Names are
checked again when they are resolved (``nexus3d.domain.egress``)."""

from collections.abc import Iterator
from urllib.parse import urlsplit

from fastapi import HTTPException

from nexus3d.config import ManualSourceConfig, ProbeSourceConfig
from nexus3d.domain.egress import EgressGuard
from nexus3d.preferences.store import Preferences

_PORTS = {"http": 80, "https": 443}


def url_target(url: str) -> tuple[str, int] | None:
    parts = urlsplit(url)
    if not parts.hostname:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    return parts.hostname, port or _PORTS.get(parts.scheme, 80)


def targets(preferences: Preferences) -> Iterator[tuple[str, str, int]]:
    """(what, host, port) of everything Nexus3d connects to on someone's word."""
    for source in preferences.sources:
        if isinstance(source, ProbeSourceConfig):
            for e in source.endpoints:
                if found := url_target(e.url):
                    yield f"website {e.name}", *found
        elif isinstance(source, ManualSourceConfig):
            for r in source.resources:
                check = r.check
                if check is None:
                    continue
                if check.kind == "http":
                    if found := url_target(getattr(check, "url", "")):
                        yield f"check of {r.name}", *found
                else:
                    yield (
                        f"check of {r.name}",
                        getattr(check, "host", ""),
                        getattr(check, "port", 0),
                    )
    if preferences.assistant.base_url and (found := url_target(preferences.assistant.base_url)):
        yield "the AI's address", *found


def refuse_new_targets(guard: EgressGuard, before: Preferences, after: Preferences) -> None:
    """422 for a target added or changed in ``after`` that the rules refuse; targets that
    were there before stay (a stricter rule must not block unrelated saves)."""
    old = {(host, port) for _, host, port in targets(before)}
    for what, host, port in targets(after):
        if (host, port) in old:
            continue
        why = guard.check_static(host, port)
        if why:
            raise HTTPException(422, f"Not allowed for the {what}: {host} is {why}")


def refuse_target(guard: EgressGuard, what: str, host: str, port: int) -> None:
    why = guard.check_static(host, port)
    if why:
        raise HTTPException(422, f"Not allowed for the {what}: {host} is {why}")
