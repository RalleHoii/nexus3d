"""Add, change, delete and restore single resources from the console views (M7c).

Only resources the console manages can be changed here: devices and services declared
by hand, and websites of the console's probe source. Every change goes through
``apply_change`` (serialised, validated like the settings, audited). A deletion
returns everything ``restore`` needs to undo it exactly, including the dependencies
that pointed at the resource. Sources shadowed by ``nexus.yaml`` are not in effect and
are left as they are.
"""

import posixpath
from collections.abc import Callable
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


class RestoredManual(ManualResult):
    dropped: list[str] = Field(default_factory=list)
    """Dependencies of the restored resource on resources that are gone since."""


class Dependent(_Body):
    source: SourceName
    name: str = Field(min_length=1, max_length=100)
    ref: str = Field(min_length=1, max_length=200)
    """The reference that was removed from ``name``'s ``depends_on``."""
    position: int = Field(default=0, ge=0, le=50)
    """Where it was in ``depends_on``, so that a restore is exact."""


class DeletedManualResource(_Body):
    source: SourceName
    source_zone: str | None = Field(default=None, max_length=100)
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
    dependents: list[Dependent] = Field(default_factory=list, max_length=1000)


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


def _with_sources(p: Preferences, sources: list[object]) -> Preferences:
    return Preferences.model_validate({**p.model_dump(), "sources": sources})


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
    return _with_sources(p, sources)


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


# --- references to a resource from the sources declared by hand ---


def _forms_of_manual(source: str, name: str) -> Callable[[str], set[str]]:
    """How each source refers to ``source``/``name``: in its own source plainly or as
    ``<source>/<name>``, from any other only the latter."""
    return lambda owner: {f"{source}/{name}"} | ({name} if owner == source else set())


def _forms_of_site(source: str, name: str) -> Callable[[str], set[str]]:
    return lambda _owner: {f"{source}/site:{name}"}


def _rewrite_refs(
    sources: list[object],
    skip: set[str],
    forms: Callable[[str], set[str]],
    replace: Callable[[str], str] | None,
) -> tuple[list[object], list[Dependent]]:
    """``sources`` with the references in ``forms`` replaced (or removed when
    ``replace`` is None), and the references that were removed. Sources in ``skip``
    (shadowed by ``nexus.yaml``) are left as they are."""
    removed: list[Dependent] = []
    out: list[object] = []
    for s in sources:
        if not isinstance(s, ManualSourceConfig) or s.name in skip:
            out.append(s)
            continue
        targets = forms(s.name)
        resources = []
        for r in s.resources:
            if any(d in targets for d in r.depends_on):
                if replace is None:
                    removed += [
                        Dependent(source=s.name, name=r.name, ref=d, position=i)
                        for i, d in enumerate(r.depends_on)
                        if d in targets
                    ]
                    deps = [d for d in r.depends_on if d not in targets]
                else:  # the same form, in the same place
                    deps = [replace(d) if d in targets else d for d in r.depends_on]
                r = r.model_copy(update={"depends_on": deps})
            resources.append(r)
        out.append(s.model_copy(update={"resources": resources}))
    return out, removed


def _restore_refs(
    sources: list[object],
    skip: set[str],
    dependents: list[Dependent],
    forms: Callable[[str], set[str]],
) -> list[object]:
    """Put removed references back at their places. Only references to the restored
    resource itself are accepted: a restore cannot add anything else."""
    for d in dependents:
        if d.ref not in forms(d.source):
            raise HTTPException(422, f"{d.ref!r} does not refer to the restored resource")
    out: list[object] = []
    for s in sources:
        if not isinstance(s, ManualSourceConfig) or s.name in skip:
            out.append(s)
            continue
        wanted = sorted((d for d in dependents if d.source == s.name), key=lambda d: d.position)
        resources = []
        for r in s.resources:
            deps = list(r.depends_on)
            for d in wanted:
                if d.name == r.name and d.ref not in deps:
                    deps.insert(min(d.position, len(deps)), d.ref)
            resources.append(
                r if deps == r.depends_on else r.model_copy(update={"depends_on": deps})
            )
        out.append(s.model_copy(update={"resources": resources}))
    return out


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
            sources, _ = _rewrite_refs(
                sources,
                taken_names(context),
                _forms_of_manual(source, name),
                lambda d: body.name if d == name else f"{source}/{body.name}",
            )
        detail = f"changed {source}/{name}" + (f" (now {body.name})" if body.name != name else "")
        return Changed(_with_sources(p, sources), detail)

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
        sources, dependents = _rewrite_refs(
            list(p.sources), taken_names(context), _forms_of_manual(source, name), None
        )
        sources = [
            s.model_copy(update={"resources": [r for r in s.resources if r.name != name]})
            if isinstance(s, ManualSourceConfig) and s.name == source
            else s
            for s in sources
        ]
        deleted["value"] = DeletedManualResource(
            source=source,
            source_zone=current.zone,
            index=index,
            resource=resource,
            dependents=dependents,
        )
        return Changed(_with_sources(p, sources), f"deleted {source}/{name}")

    await apply_change(context, user, change)
    return deleted["value"]


@router.post("/manual/restore", operation_id="restoreManualResource")
async def restore_manual(
    body: DeletedManualResource, context: ContextDep, user: UserDep
) -> RestoredManual:
    """Undo a deletion: the resource at its place and the dependencies on it. Its own
    dependencies on resources that are gone since are left out and named."""
    dropped: list[str] = []

    def change(p: Preferences, _key: str | None) -> Changed:
        dropped.clear()
        manual = [s for s in _console(context, p) if isinstance(s, ManualSourceConfig)]
        current = next((s for s in manual if s.name == body.source), None)
        if current is not None and body.resource.name in {r.name for r in current.resources}:
            raise HTTPException(409, f"{body.resource.name!r} exists already in {body.source!r}")
        if current is None and body.source in {s.name for s in p.sources} | taken_names(context):
            raise HTTPException(409, f"{body.source!r} is not a source declared by hand")
        present = {r.name for r in current.resources} if current else set()
        own = f"{body.source}/"
        keep = []
        for ref in body.resource.depends_on:
            local = ref.removeprefix(own)
            if "/" not in local and local not in present:
                dropped.append(ref)
            else:
                keep.append(ref)
        resource = body.resource.model_copy(update={"depends_on": keep})
        if current is None:
            new = ManualSourceConfig(
                kind="manual", name=body.source, zone=body.source_zone, resources=[resource]
            )
        else:
            resources = list(current.resources)
            resources.insert(min(body.index, len(resources)), resource)
            new = current.model_copy(update={"resources": resources})
        p = _with_source(p, current, new)
        sources = _restore_refs(
            list(p.sources),
            taken_names(context),
            body.dependents,
            _forms_of_manual(body.source, body.resource.name),
        )
        detail = f"restored {body.source}/{body.resource.name}"
        if body.dependents:
            detail += f" and {len(body.dependents)} dependencies on it"
        return Changed(_with_sources(p, sources), detail)

    await apply_change(context, user, change)
    kept = [d for d in body.resource.depends_on if d not in dropped]
    return RestoredManual(
        source=body.source,
        resource=body.resource.model_copy(update={"depends_on": kept}),
        dropped=dropped,
    )


# --- websites of the console's probe source ---


def _site_name(url: str, used: set[str]) -> str:
    parts = urlsplit(url)
    # "/a/../b" and "/b" are the same page; names never contain "." or ".." parts.
    path = posixpath.normpath(parts.path) if parts.path else ""
    path = "" if path in (".", "/", "//") else path.rstrip("/")
    base = (parts.netloc + path)[:190] or "site"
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
    """Change a website; renaming keeps the dependencies on it."""

    def change(p: Preferences, _key: str | None) -> Changed:
        current = _probe(context, p, source)
        names = [e.name for e in current.endpoints]
        if name not in names:
            raise HTTPException(404, f"No website {name!r} in {source!r}")
        if body.name != name and body.name in names:
            raise HTTPException(409, f"{body.name!r} exists already")
        endpoints = [body if e.name == name else e for e in current.endpoints]
        p = _with_source(p, current, current.model_copy(update={"endpoints": endpoints}))
        sources: list[object] = list(p.sources)
        if body.name != name:
            sources, _ = _rewrite_refs(
                sources,
                taken_names(context),
                _forms_of_site(source, name),
                lambda _d: f"{source}/site:{body.name}",
            )
        return Changed(_with_sources(p, sources), f"website changed {source}/{name}")

    await apply_change(context, user, change)
    return WebsiteResult(source=source, endpoint=body)


@router.delete("/websites/{source}/{name:path}", operation_id="deleteWebsite")
async def delete_website(
    source: str, name: str, context: ContextDep, user: UserDep
) -> DeletedWebsite:
    """Delete a website and the dependencies on it; the answer restores it exactly."""
    deleted: dict[str, DeletedWebsite] = {}

    def change(p: Preferences, _key: str | None) -> Changed:
        current = _probe(context, p, source)
        index = next((i for i, e in enumerate(current.endpoints) if e.name == name), None)
        if index is None:
            raise HTTPException(404, f"No website {name!r} in {source!r}")
        endpoints = [e for e in current.endpoints if e.name != name]
        # A probe source needs an endpoint: the last one takes the source with it.
        new = current.model_copy(update={"endpoints": endpoints}) if endpoints else None
        p = _with_source(p, current, new)
        sources, dependents = _rewrite_refs(
            list(p.sources), taken_names(context), _forms_of_site(source, name), None
        )
        deleted["value"] = DeletedWebsite(
            source=source,
            source_zone=current.zone,
            index=index,
            endpoint=current.endpoints[index],
            dependents=dependents,
        )
        return Changed(_with_sources(p, sources), f"website deleted {source}/{name}")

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
        p = _with_source(p, current, new)
        sources = _restore_refs(
            list(p.sources),
            taken_names(context),
            body.dependents,
            _forms_of_site(body.source, body.endpoint.name),
        )
        return Changed(
            _with_sources(p, sources), f"website restored {body.source}/{body.endpoint.name}"
        )

    await apply_change(context, user, change)
    return WebsiteResult(source=body.source, endpoint=body.endpoint)
