"""Add, change, delete and restore single resources from the console views (M7c).

Only resources the console manages can be changed here: devices and services declared
by hand, and websites of the console's probe source. Every change goes through
``apply_change`` (serialised, validated like the settings, audited). A deletion
returns everything ``restore`` needs to undo it exactly, including the dependencies
that pointed at the resource.
"""

from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

from nexus3d.api.context import AppContext, ContextDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import UserDep
from nexus3d.api.v1.changes import Changed, apply_change, taken_names
from nexus3d.config import (
    NAME,
    EndpointConfig,
    ManualResource,
    ManualSourceConfig,
    ProbeSourceConfig,
)
from nexus3d.preferences.store import Preferences

router = APIRouter(
    prefix="/inventory",
    tags=["manage"],
    responses={**PROBLEM_RESPONSES, 409: PROBLEM_RESPONSES[404]},
)

SourceName = Annotated[str, Field(pattern=NAME)]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NewManualResource(_Body):
    source: SourceName | None = None
    """Manual source to add to; default: the console's first, or a new ``inventory``."""
    resource: ManualResource


class ManualResult(BaseModel):
    source: str
    resource: ManualResource


class Dependent(BaseModel):
    source: str
    name: str
    ref: str
    """The reference that was removed from ``name``'s ``depends_on``."""


class DeletedManualResource(_Body):
    source: SourceName
    index: int = Field(ge=0)
    resource: ManualResource
    dependents: list[Dependent] = Field(default_factory=list, max_length=1000)


class NewWebsite(_Body):
    url: str = Field(max_length=2000)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    """Default: host and path of the URL."""
    source: SourceName | None = None


class WebsiteResult(BaseModel):
    source: str
    endpoint: EndpointConfig


class DeletedWebsite(_Body):
    source: SourceName
    source_zone: str | None = Field(default=None, max_length=100)
    index: int = Field(ge=0)
    endpoint: EndpointConfig


def _console(context: AppContext, p: Preferences) -> list[ManualSourceConfig | ProbeSourceConfig]:
    taken = taken_names(context)
    return [
        s
        for s in p.sources
        if s.name not in taken and isinstance(s, (ManualSourceConfig, ProbeSourceConfig))
    ]


def _free(base: str, context: AppContext, p: Preferences) -> str:
    used = taken_names(context) | {s.name for s in p.sources}
    name = base
    for i in range(2, 1000):
        if name not in used:
            return name
        name = f"{base}-{i}"
    raise HTTPException(409, "No free source name")


def _with_source(
    p: Preferences, source: ManualSourceConfig | ProbeSourceConfig | None, new: object
) -> Preferences:
    """Preferences with ``source`` replaced by ``new`` (added if ``source`` is None,
    removed if ``new`` is None); validated as a whole."""
    sources: list[object] = []
    for s in p.sources:
        if s is source:
            if new is not None:
                sources.append(new)
        else:
            sources.append(s)
    if source is None and new is not None:
        sources.append(new)
    return Preferences.model_validate({**p.model_dump(), "sources": sources})


def _manual(context: AppContext, p: Preferences, name: str) -> ManualSourceConfig:
    for s in _console(context, p):
        if s.name == name and isinstance(s, ManualSourceConfig):
            return s
    raise HTTPException(404, f"No source {name!r} declared by hand in the console")


def _probe(context: AppContext, p: Preferences, name: str) -> ProbeSourceConfig:
    for s in _console(context, p):
        if s.name == name and isinstance(s, ProbeSourceConfig):
            return s
    raise HTTPException(404, f"No website source {name!r} in the console")


def _rename_refs(
    sources: list[object], source: str, old: str, new: str | None
) -> tuple[list[object], list[Dependent]]:
    """``sources`` with references to ``source``/``old`` renamed to ``new`` (or removed
    when ``new`` is None), and the references that were removed."""
    removed: list[Dependent] = []
    out: list[object] = []
    for s in sources:
        if not isinstance(s, ManualSourceConfig):
            out.append(s)
            continue
        # In its own source, a resource is named plainly or as ``<source>/<name>``.
        targets = {f"{source}/{old}"} | ({old} if s.name == source else set())
        resources = []
        for r in s.resources:
            if hit := [d for d in r.depends_on if d in targets]:
                if new is None:
                    removed += [Dependent(source=s.name, name=r.name, ref=d) for d in hit]
                    deps = [d for d in r.depends_on if d not in targets]
                else:  # the same form, in the same place
                    deps = [
                        (new if d == old else f"{source}/{new}") if d in targets else d
                        for d in r.depends_on
                    ]
                r = r.model_copy(update={"depends_on": deps})
            resources.append(r)
        out.append(s.model_copy(update={"resources": resources}))
    return out, removed


# --- resources declared by hand ---


@router.post("/manual", operation_id="addManualResource", status_code=status.HTTP_201_CREATED)
async def add_manual(body: NewManualResource, context: ContextDep, user: UserDep) -> ManualResult:
    result: dict[str, str] = {}

    def change(p: Preferences, _key: str | None) -> Changed:
        manual = [s for s in _console(context, p) if isinstance(s, ManualSourceConfig)]
        source = (
            next((s for s in manual if s.name == body.source), None)
            if body.source
            else (manual[0] if manual else None)
        )
        if (
            body.source
            and source is None
            and body.source in {s.name for s in p.sources} | taken_names(context)
        ):
            raise HTTPException(409, f"{body.source!r} is not a source declared by hand")
        if source is not None and body.resource.name in {r.name for r in source.resources}:
            raise HTTPException(409, f"{body.resource.name!r} exists already in {source.name!r}")
        if source is None:
            name = body.source or _free("inventory", context, p)
            new = ManualSourceConfig(kind="manual", name=name, resources=[body.resource])
        else:
            name = source.name
            new = source.model_copy(update={"resources": [*source.resources, body.resource]})
        result["source"] = name
        return Changed(_with_source(p, source, new), f"added {name}/{body.resource.name}")

    await apply_change(context, user, change)
    return ManualResult(source=result["source"], resource=body.resource)


@router.put("/manual/{source}/{name:path}", operation_id="updateManualResource")
async def update_manual(
    source: str, name: str, body: ManualResource, context: ContextDep, user: UserDep
) -> ManualResult:
    """Change a resource; renaming keeps the dependencies on it."""

    def change(p: Preferences, _key: str | None) -> Changed:
        current = _manual(context, p, source)
        names = [r.name for r in current.resources]
        if name not in names:
            raise HTTPException(404, f"No resource {name!r} in {source!r}")
        if body.name != name and body.name in names:
            raise HTTPException(409, f"{body.name!r} exists already in {source!r}")
        resources = [body if r.name == name else r for r in current.resources]
        sources: list[object] = [
            s.model_copy(update={"resources": resources}) if s is current else s for s in p.sources
        ]
        if body.name != name:
            sources, _ = _rename_refs(sources, source, name, body.name)
        p = Preferences.model_validate({**p.model_dump(), "sources": sources})
        detail = f"changed {source}/{name}" + (f" (now {body.name})" if body.name != name else "")
        return Changed(p, detail)

    await apply_change(context, user, change)
    return ManualResult(source=source, resource=body)


@router.delete("/manual/{source}/{name:path}", operation_id="deleteManualResource")
async def delete_manual(
    source: str, name: str, context: ContextDep, user: UserDep
) -> DeletedManualResource:
    """Delete a resource and the dependencies on it; the answer restores it exactly."""
    deleted: dict[str, DeletedManualResource] = {}

    def change(p: Preferences, _key: str | None) -> Changed:
        current = _manual(context, p, source)
        index = next((i for i, r in enumerate(current.resources) if r.name == name), None)
        if index is None:
            raise HTTPException(404, f"No resource {name!r} in {source!r}")
        resource = current.resources[index]
        sources, dependents = _rename_refs(list(p.sources), source, name, None)
        remaining = [
            s for s in sources if not (isinstance(s, ManualSourceConfig) and s.name == source)
        ]
        stripped = next(
            s for s in sources if isinstance(s, ManualSourceConfig) and s.name == source
        )
        resources = [r for r in stripped.resources if r.name != name]
        remaining.insert(
            next(i for i, s in enumerate(p.sources) if s.name == source),
            stripped.model_copy(update={"resources": resources}),
        )
        deleted["value"] = DeletedManualResource(
            source=source, index=index, resource=resource, dependents=dependents
        )
        return Changed(
            Preferences.model_validate({**p.model_dump(), "sources": remaining}),
            f"deleted {source}/{name}",
        )

    await apply_change(context, user, change)
    return deleted["value"]


@router.post("/manual/restore", operation_id="restoreManualResource")
async def restore_manual(
    body: DeletedManualResource, context: ContextDep, user: UserDep
) -> ManualResult:
    """Undo a deletion: the resource at its place and the dependencies that still apply."""

    def change(p: Preferences, _key: str | None) -> Changed:
        manual = [s for s in _console(context, p) if isinstance(s, ManualSourceConfig)]
        current = next((s for s in manual if s.name == body.source), None)
        if current is not None and body.resource.name in {r.name for r in current.resources}:
            raise HTTPException(409, f"{body.resource.name!r} exists already in {body.source!r}")
        if current is None:
            if body.source in {s.name for s in p.sources} | taken_names(context):
                raise HTTPException(409, f"{body.source!r} is not a source declared by hand")
            new = ManualSourceConfig(kind="manual", name=body.source, resources=[body.resource])
        else:
            resources = list(current.resources)
            resources.insert(min(body.index, len(resources)), body.resource)
            new = current.model_copy(update={"resources": resources})
        p = _with_source(p, current, new)
        sources: list[object] = []
        for s in p.sources:
            if isinstance(s, ManualSourceConfig):
                wanted: dict[str, list[str]] = {}
                for d in body.dependents:
                    if d.source == s.name:
                        wanted.setdefault(d.name, []).append(d.ref)
                resources = []
                for r in s.resources:
                    if missing := [
                        ref for ref in wanted.get(r.name, []) if ref not in r.depends_on
                    ]:
                        r = r.model_copy(update={"depends_on": [*r.depends_on, *missing]})
                    resources.append(r)
                s = s.model_copy(update={"resources": resources})
            sources.append(s)
        p = Preferences.model_validate({**p.model_dump(), "sources": sources})
        return Changed(p, f"restored {body.source}/{body.resource.name}")

    await apply_change(context, user, change)
    return ManualResult(source=body.source, resource=body.resource)


# --- websites of the console's probe source ---


def _site_name(url: str, used: set[str]) -> str:
    parts = urlsplit(url)
    base = (parts.netloc + parts.path.rstrip("/"))[:190] or "site"
    name = base
    for i in range(2, 1000):
        if name not in used:
            return name
        name = f"{base}-{i}"
    return name


@router.post("/websites", operation_id="addWebsite", status_code=status.HTTP_201_CREATED)
async def add_website(body: NewWebsite, context: ContextDep, user: UserDep) -> WebsiteResult:
    result: dict[str, object] = {}

    def change(p: Preferences, _key: str | None) -> Changed:
        probes = [s for s in _console(context, p) if isinstance(s, ProbeSourceConfig)]
        source = (
            next((s for s in probes if s.name == body.source), None)
            if body.source
            else (probes[0] if probes else None)
        )
        if (
            body.source
            and source is None
            and body.source in {s.name for s in p.sources} | taken_names(context)
        ):
            raise HTTPException(409, f"{body.source!r} is not a website source")
        used = {e.name for e in source.endpoints} if source else set()
        if body.name and body.name in used:
            raise HTTPException(409, f"{body.name!r} exists already")
        endpoint = EndpointConfig(name=body.name or _site_name(body.url, used), url=body.url)
        if source is None:
            name = body.source or _free("websites", context, p)
            new = ProbeSourceConfig(kind="probe", name=name, zone="websites", endpoints=[endpoint])
        else:
            name = source.name
            new = source.model_copy(update={"endpoints": [*source.endpoints, endpoint]})
        result.update(source=name, endpoint=endpoint)
        return Changed(_with_source(p, source, new), f"website added {name}/{endpoint.name}")

    await apply_change(context, user, change)
    return WebsiteResult(source=str(result["source"]), endpoint=result["endpoint"])  # type: ignore[arg-type]


@router.put("/websites/{source}/{name:path}", operation_id="updateWebsite")
async def update_website(
    source: str, name: str, body: EndpointConfig, context: ContextDep, user: UserDep
) -> WebsiteResult:
    def change(p: Preferences, _key: str | None) -> Changed:
        current = _probe(context, p, source)
        names = [e.name for e in current.endpoints]
        if name not in names:
            raise HTTPException(404, f"No website {name!r} in {source!r}")
        if body.name != name and body.name in names:
            raise HTTPException(409, f"{body.name!r} exists already")
        endpoints = [body if e.name == name else e for e in current.endpoints]
        new = current.model_copy(update={"endpoints": endpoints})
        return Changed(_with_source(p, current, new), f"website changed {source}/{name}")

    await apply_change(context, user, change)
    return WebsiteResult(source=source, endpoint=body)


@router.delete("/websites/{source}/{name:path}", operation_id="deleteWebsite")
async def delete_website(
    source: str, name: str, context: ContextDep, user: UserDep
) -> DeletedWebsite:
    deleted: dict[str, DeletedWebsite] = {}

    def change(p: Preferences, _key: str | None) -> Changed:
        current = _probe(context, p, source)
        index = next((i for i, e in enumerate(current.endpoints) if e.name == name), None)
        if index is None:
            raise HTTPException(404, f"No website {name!r} in {source!r}")
        endpoints = [e for e in current.endpoints if e.name != name]
        # A probe source needs an endpoint: the last one takes the source with it.
        new = current.model_copy(update={"endpoints": endpoints}) if endpoints else None
        deleted["value"] = DeletedWebsite(
            source=source, source_zone=current.zone, index=index, endpoint=current.endpoints[index]
        )
        return Changed(_with_source(p, current, new), f"website deleted {source}/{name}")

    await apply_change(context, user, change)
    return deleted["value"]


@router.post("/websites/restore", operation_id="restoreWebsite")
async def restore_website(
    body: DeletedWebsite, context: ContextDep, user: UserDep
) -> WebsiteResult:
    def change(p: Preferences, _key: str | None) -> Changed:
        probes = [s for s in _console(context, p) if isinstance(s, ProbeSourceConfig)]
        current = next((s for s in probes if s.name == body.source), None)
        if current is not None and body.endpoint.name in {e.name for e in current.endpoints}:
            raise HTTPException(409, f"{body.endpoint.name!r} exists already")
        if current is None:
            if body.source in {s.name for s in p.sources} | taken_names(context):
                raise HTTPException(409, f"{body.source!r} is not a website source")
            new = ProbeSourceConfig(
                kind="probe", name=body.source, zone=body.source_zone, endpoints=[body.endpoint]
            )
        else:
            endpoints = list(current.endpoints)
            endpoints.insert(min(body.index, len(endpoints)), body.endpoint)
            new = current.model_copy(update={"endpoints": endpoints})
        return Changed(
            _with_source(p, current, new), f"website restored {body.source}/{body.endpoint.name}"
        )

    await apply_change(context, user, change)
    return WebsiteResult(source=body.source, endpoint=body.endpoint)
