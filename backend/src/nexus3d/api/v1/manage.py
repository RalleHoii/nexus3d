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
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from nexus3d.api import scope as area
from nexus3d.api.context import AppContext, ContextDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import OperatorDep
from nexus3d.api.v1.changes import AREA, Changed, apply_change, first_error, taken_names
from nexus3d.config import (
    HAND_RELATIONS,
    MAX_DECLARED,
    NAME,
    DisplayText,
    EndpointConfig,
    ExpectStatus,
    ManualResource,
    ManualSourceConfig,
    ProbeSourceConfig,
    Tags,
)
from nexus3d.domain import RelationType
from nexus3d.preferences import store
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


def _hand_relation(kind: RelationType) -> RelationType:
    if kind not in HAND_RELATIONS:
        raise ValueError(f"resources declared by hand cannot have {kind.value!r} relations")
    return kind


class Dependent(_Body):
    source: SourceName
    name: str = Field(min_length=1, max_length=100)
    ref: str = Field(min_length=1, max_length=200)
    """The reference that was removed from ``name``."""
    type: RelationType = RelationType.DEPENDS_ON
    """Which of its relations the reference was in (``depends_on``, ``runs_on``…)."""
    position: int = Field(default=0, ge=0, le=50)
    """Where it was in that list, so that a restore is exact."""

    _type = field_validator("type")(_hand_relation)


class DeletedManualResource(_Body):
    source: SourceName
    source_zone: str | None = Field(default=None, max_length=100)
    index: int = Field(ge=0)
    resource: ManualResource
    dependents: list[Dependent] = Field(default_factory=list, max_length=MAX_DECLARED)
    source_index: int | None = Field(default=None, ge=0)
    """Where the source was among the sources, if a restore has to add it again."""


class NewWebsite(_Body):
    url: str = Field(max_length=2000)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    """Default: host and path of the URL."""
    source: SourceName | None = None
    expect_status: ExpectStatus = Field(default_factory=list, max_length=50)
    """Accepted codes or classes (``"2xx"``); empty: 200 to 399."""


class WebsiteResult(BaseModel):
    source: str
    endpoint: EndpointConfig


class DeletedWebsite(_Body):
    source: SourceName
    source_zone: str | None = Field(default=None, max_length=100)
    index: int = Field(ge=0)
    endpoint: EndpointConfig
    dependents: list[Dependent] = Field(default_factory=list, max_length=MAX_DECLARED)
    source_index: int | None = Field(default=None, ge=0)
    """Where the source was among the sources: the last website takes its source along."""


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
    p: Preferences,
    source: ManualSourceConfig | ProbeSourceConfig | None,
    new: object,
    at: int | None = None,
) -> Preferences:
    """Preferences with ``source`` replaced by ``new`` (added at ``at`` or at the end if
    ``source`` is None, removed if ``new`` is None); validated as a whole."""
    sources: list[object] = []
    for s in p.sources:
        if s is source:
            if new is not None:
                sources.append(new)
        else:
            sources.append(s)
    if source is None and new is not None:
        sources.insert(len(sources) if at is None else min(at, len(sources)), new)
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

_FIELD = {
    RelationType.DEPENDS_ON: "depends_on",
    RelationType.CONNECTS_TO: "connects_to",
    RelationType.MEMBER_OF: "member_of",
}


def refs_of(r: ManualResource) -> dict[RelationType, list[str]]:
    """The references of ``r`` per relation type; ``runs_on`` as a list of at most one."""
    return {
        RelationType.DEPENDS_ON: list(r.depends_on),
        RelationType.RUNS_ON: [r.runs_on] if r.runs_on is not None else [],
        RelationType.CONNECTS_TO: list(r.connects_to),
        RelationType.MEMBER_OF: list(r.member_of),
    }


def with_refs(r: ManualResource, refs: dict[RelationType, list[str]]) -> ManualResource:
    if refs == refs_of(r):
        return r
    update: dict[str, object] = {field: refs[kind] for kind, field in _FIELD.items()}
    update["runs_on"] = refs[RelationType.RUNS_ON][0] if refs[RelationType.RUNS_ON] else None
    return r.model_copy(update=update)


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
    ``replace`` is None) in every relation, and the references that were removed.
    Sources in ``skip`` (shadowed by ``nexus.yaml``) are left as they are."""
    removed: list[Dependent] = []
    out: list[object] = []
    for s in sources:
        if not isinstance(s, ManualSourceConfig) or s.name in skip:
            out.append(s)
            continue
        targets = forms(s.name)
        resources = []
        for r in s.resources:
            refs = refs_of(r)
            for kind, values in refs.items():
                if not any(d in targets for d in values):
                    continue
                if replace is None:
                    removed += [
                        Dependent(source=s.name, name=r.name, ref=d, type=kind, position=i)
                        for i, d in enumerate(values)
                        if d in targets
                    ]
                    refs[kind] = [d for d in values if d not in targets]
                else:  # the same form, in the same place
                    refs[kind] = [replace(d) if d in targets else d for d in values]
            resources.append(with_refs(r, refs))
        out.append(s.model_copy(update={"resources": resources}))
    return out, removed


def _check_refs(dependents: list[Dependent], forms: Callable[[str], set[str]]) -> None:
    """Only references to the restored resource itself are accepted: a restore cannot
    add anything else."""
    for d in dependents:
        if d.ref not in forms(d.source):
            raise HTTPException(422, f"{d.ref!r} does not refer to the restored resource")


def _put_back(sources: list[object], skip: set[str], dependents: list[Dependent]) -> list[object]:
    """Put removed references back at their places, in one pass over the sources."""
    if not dependents:
        return sources
    wanted: dict[tuple[str, str], list[Dependent]] = {}
    for d in sorted(dependents, key=lambda d: d.position):
        wanted.setdefault((d.source, d.name), []).append(d)
    touched = {source for source, _ in wanted}
    out: list[object] = []
    for s in sources:
        if not isinstance(s, ManualSourceConfig) or s.name in skip or s.name not in touched:
            out.append(s)
            continue
        resources = []
        for r in s.resources:
            mine = wanted.get((s.name, r.name))
            if not mine:
                resources.append(r)
                continue
            refs = refs_of(r)
            for d in mine:
                values = refs[d.type]
                if d.ref in values:
                    continue
                if d.type is RelationType.RUNS_ON:
                    if not values:  # it runs on something else since: that stays
                        values.append(d.ref)
                else:
                    values.insert(min(d.position, len(values)), d.ref)
            resources.append(with_refs(r, refs))
        out.append(s.model_copy(update={"resources": resources}))
    return out


def _restore_refs(
    sources: list[object],
    skip: set[str],
    dependents: list[Dependent],
    forms: Callable[[str], set[str]],
) -> list[object]:
    """Put removed references back at their places (see ``_check_refs``)."""
    _check_refs(dependents, forms)
    return _put_back(sources, skip, dependents)


def _gone_refs(resource: ManualResource, source: str, present: set[str]) -> list[str]:
    """References of ``resource`` to resources of its own source that are not present."""
    own = f"{source}/"
    return [
        ref
        for _kind, ref in resource.relations()
        if "/" not in (local := ref.removeprefix(own)) and local not in present
    ]


def _without_refs(resource: ManualResource, refs: list[str]) -> ManualResource:
    return with_refs(
        resource, {k: [r for r in v if r not in refs] for k, v in refs_of(resource).items()}
    )


# --- resources declared by hand ---


@router.post("/manual", operation_id="addManualResource", status_code=status.HTTP_201_CREATED)
async def add_manual(
    body: NewManualResource, context: ContextDep, user: OperatorDep
) -> ManualResult:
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
    source: str, name: str, body: ManualResource, context: ContextDep, user: OperatorDep
) -> ManualResult:
    """Change a resource; renaming keeps the dependencies on it. References a user
    with a scope cannot see are kept as they are (it was never shown them)."""
    refs: set[str] | None = None
    if not user.everything:
        with context.session_factory() as session:
            refs = area.visible_refs(session, user, store.load(session))

    def change(p: Preferences, _key: str | None) -> Changed:
        current = _manual(context, p, source)
        names = [r.name for r in current.resources]
        if name not in names:
            raise HTTPException(404, f"No resource {name!r} in {source!r}")
        if body.name != name and body.name in names:
            raise HTTPException(409, f"{body.name!r} exists already in {source!r}")
        old = next(r for r in current.resources if r.name == name)
        new = area.with_hidden_refs(body, old, source, refs)
        resources = [new if r.name == name else r for r in current.resources]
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
    source: str, name: str, context: ContextDep, user: OperatorDep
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
    body: DeletedManualResource, context: ContextDep, user: OperatorDep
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
        dropped.extend(_gone_refs(body.resource, body.source, present))
        resource = _without_refs(body.resource, dropped)
        if current is None:
            new = ManualSourceConfig(
                kind="manual", name=body.source, zone=body.source_zone, resources=[resource]
            )
        else:
            resources = list(current.resources)
            resources.insert(min(body.index, len(resources)), resource)
            new = current.model_copy(update={"resources": resources})
        p = _with_source(p, current, new, body.source_index)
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
    return RestoredManual(
        source=body.source, resource=_without_refs(body.resource, dropped), dropped=dropped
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
async def add_website(body: NewWebsite, context: ContextDep, user: OperatorDep) -> WebsiteResult:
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
        endpoint = EndpointConfig(
            name=body.name or _site_name(body.url, used),
            url=body.url,
            expect_status=body.expect_status,
        )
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
    source: str, name: str, body: EndpointConfig, context: ContextDep, user: OperatorDep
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
    source: str, name: str, context: ContextDep, user: OperatorDep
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
        at = next(i for i, s in enumerate(p.sources) if s is current)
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
            source_index=None if new is not None else at,
        )
        return Changed(_with_sources(p, sources), f"website deleted {source}/{name}")

    await apply_change(context, user, change)
    return deleted["value"]


@router.post("/websites/restore", operation_id="restoreWebsite")
async def restore_website(
    body: DeletedWebsite, context: ContextDep, user: OperatorDep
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
        p = _with_source(p, current, new, body.source_index)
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


# --- relations made in the views (ADR 0017) ---


class RelationChange(_Body):
    """A relation from a resource declared by hand to any resource, also a discovered
    one: the relation is stored with the resource it starts at, never with the other."""

    source: SourceName
    name: str = Field(min_length=1, max_length=100)
    type: RelationType
    to_source: str = Field(pattern=NAME)
    to_id: str = Field(min_length=1, max_length=255)
    """The external id of the other resource in its source."""
    position: int | None = Field(default=None, ge=0, le=50)
    """Where to put it among the relations of its type (to undo a removal exactly)."""

    _type = field_validator("type")(_hand_relation)


class RelationResult(BaseModel):
    source: str
    name: str
    type: RelationType
    ref: str
    """How ``name`` refers to the other resource."""
    position: int
    replaced: str | None = None
    """``runs_on`` only: what it ran on before."""


def _ref_forms(body: RelationChange) -> tuple[str, set[str]]:
    """The reference to write, and every form that means the same resource."""
    full = f"{body.to_source}/{body.to_id}"
    if body.to_source == body.source:
        return body.to_id, {body.to_id, full}
    return full, {full}


def _resource(source: ManualSourceConfig, name: str) -> ManualResource:
    for r in source.resources:
        if r.name == name:
            return r
    raise HTTPException(404, f"No resource {name!r} in {source.name!r}")


def _replace_resource(
    p: Preferences, source: ManualSourceConfig, new: ManualResource
) -> Preferences:
    resources = [new if r.name == new.name else r for r in source.resources]
    return _with_source(p, source, source.model_copy(update={"resources": resources}))


@router.post("/relations", operation_id="addRelation", status_code=status.HTTP_201_CREATED)
async def add_relation(
    body: RelationChange, context: ContextDep, user: OperatorDep
) -> RelationResult:
    """Connect a resource declared by hand to another resource. ``runs_on`` replaces
    what it ran on before (a resource runs on one host)."""
    result: dict[str, RelationResult] = {}
    visible: set[str] | None = None
    if not user.everything:
        with context.session_factory() as session:
            visible = area.visible_refs(session, user, store.load(session))

    def change(p: Preferences, _key: str | None) -> Changed:
        current = _manual(context, p, body.source)
        resource = _resource(current, body.name)
        ref, forms = _ref_forms(body)
        if not area.ref_visible(f"{body.to_source}/{body.to_id}", body.source, visible):
            raise HTTPException(403, AREA)  # before anything that would tell it exists
        refs = refs_of(resource)
        values = refs[body.type]
        if any(v in forms for v in values):
            raise HTTPException(409, f"{body.name!r} has this relation already")
        replaced = None
        if body.type is RelationType.RUNS_ON:
            replaced = values[0] if values else None
            values[:] = [ref]
            position = 0
        else:
            position = min(len(values), body.position if body.position is not None else 50)
            values.insert(position, ref)
        result["value"] = RelationResult(
            source=body.source,
            name=body.name,
            type=body.type,
            ref=ref,
            position=position,
            replaced=replaced,
        )
        detail = f"{body.source}/{body.name} {body.type.value} {body.to_source}/{body.to_id}"
        return Changed(_replace_resource(p, current, with_refs(resource, refs)), detail[:500])

    await apply_change(context, user, change)
    return result["value"]


@router.delete("/relations", operation_id="removeRelation")
async def remove_relation(
    context: ContextDep,
    user: OperatorDep,
    source: Annotated[str, Query(pattern=NAME)],
    name: Annotated[str, Query(min_length=1, max_length=100)],
    type: RelationType,
    to_source: Annotated[str, Query(pattern=NAME)],
    to_id: Annotated[str, Query(min_length=1, max_length=255)],
) -> RelationResult:
    """Remove a relation declared by hand; the answer can add it back at its place."""
    try:
        body = RelationChange(source=source, name=name, type=type, to_source=to_source, to_id=to_id)
    except ValidationError as exc:
        raise HTTPException(422, first_error(exc)) from None
    result: dict[str, RelationResult] = {}

    def change(p: Preferences, _key: str | None) -> Changed:
        current = _manual(context, p, body.source)
        resource = _resource(current, body.name)
        _ref, forms = _ref_forms(body)
        refs = refs_of(resource)
        values = refs[body.type]
        at = next((i for i, v in enumerate(values) if v in forms), None)
        if at is None:
            raise HTTPException(404, f"{body.name!r} has no such relation")
        ref = values.pop(at)
        result["value"] = RelationResult(
            source=body.source, name=body.name, type=body.type, ref=ref, position=at
        )
        detail = f"{body.source}/{body.name} no longer {body.type.value} {to_source}/{to_id}"
        return Changed(_replace_resource(p, current, with_refs(resource, refs)), detail[:500])

    await apply_change(context, user, change)
    return result["value"]


# --- several resources at once: templates (ADR 0017) ---


class NewManualResources(_Body):
    source: SourceName | None = None
    """Manual source to add to; default: the console's first, or a new ``inventory``."""
    resources: list[ManualResource] = Field(min_length=1, max_length=100)
    """May refer to each other by name (e.g. containers that run on a new host)."""


class ManualResults(BaseModel):
    source: str
    resources: list[ManualResource]


@router.post("/manual/many", operation_id="addManualResources", status_code=status.HTTP_201_CREATED)
async def add_manual_many(
    body: NewManualResources, context: ContextDep, user: OperatorDep
) -> ManualResults:
    """Add several resources as one change: all of them or none."""
    names = [r.name for r in body.resources]
    if len(names) != len(set(names)):
        raise HTTPException(422, "The names of the new resources must be unique")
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
        if source is not None and (
            clash := sorted(set(names) & {r.name for r in source.resources})
        ):
            raise HTTPException(409, f"Exist already in {source.name!r}: {', '.join(clash)}")
        if source is None:
            name = body.source or _free("inventory", context, p)
            new = ManualSourceConfig(kind="manual", name=name, resources=list(body.resources))
        else:
            name = source.name
            new = source.model_copy(update={"resources": [*source.resources, *body.resources]})
        result["source"] = name
        detail = f"added {len(names)} to {name}: {', '.join(names)}"
        return Changed(_with_source(p, source, new), detail[:500])

    await apply_change(context, user, change)
    return ManualResults(source=result["source"], resources=list(body.resources))


# --- bulk actions from the inventory table (ADR 0017) ---


class Item(_Body):
    kind: Literal["manual", "website"]
    source: SourceName
    name: str = Field(min_length=1, max_length=200)


class ItemZone(_Body):
    item: Item
    zone: DisplayText | None = Field(default=None, max_length=100)


class ItemTags(_Body):
    item: Item
    tags: Tags = Field(default_factory=list)


class BatchUndo(_Body):
    """What a bulk action changed, to be sent back as is to undo it."""

    zones: list[ItemZone] = Field(default_factory=list, max_length=1000)
    tags: list[ItemTags] = Field(default_factory=list, max_length=1000)
    manual: list[DeletedManualResource] = Field(default_factory=list, max_length=1000)
    websites: list[DeletedWebsite] = Field(default_factory=list, max_length=1000)


class BatchRequest(_Body):
    items: list[Item] = Field(min_length=1, max_length=1000)
    action: Literal["zone", "tag", "untag", "delete"]
    zone: DisplayText | None = Field(default=None, max_length=100)
    """``zone``: the new zone; empty means the zone of the source."""
    tag: str | None = Field(default=None, max_length=40)
    """``tag`` and ``untag``."""

    @field_validator("tag")
    @classmethod
    def _tag(cls, tag: str | None) -> str | None:
        if tag is None:
            return None
        return ItemTags(item=Item(kind="manual", source="x", name="x"), tags=[tag]).tags[0]


class BatchResult(BaseModel):
    changed: int
    skipped: list[str]
    """Items that are not (or no longer) in the console's sources."""
    undo: BatchUndo


def _entries(p: Preferences, skip: set[str]) -> dict[tuple[str, str, str], tuple[int, int]]:
    """(kind, source, name) -> (index of the source, index in it), console sources only."""
    out: dict[tuple[str, str, str], tuple[int, int]] = {}
    for si, s in enumerate(p.sources):
        if s.name in skip:
            continue
        if isinstance(s, ManualSourceConfig):
            out |= {("manual", s.name, r.name): (si, i) for i, r in enumerate(s.resources)}
        elif isinstance(s, ProbeSourceConfig):
            out |= {("website", s.name, e.name): (si, i) for i, e in enumerate(s.endpoints)}
    return out


def _item_key(item: Item) -> tuple[str, str, str]:
    return (item.kind, item.source, item.name)


def _set_fields(
    sources: list[object], at: tuple[int, int], **update: object
) -> tuple[ManualResource | EndpointConfig, ManualResource | EndpointConfig]:
    """Update one entry in place; returns (before, after)."""
    si, i = at
    s = sources[si]
    if not isinstance(s, (ManualSourceConfig, ProbeSourceConfig)):
        raise TypeError(s)
    entries: list[ManualResource | EndpointConfig] = list(
        s.resources if isinstance(s, ManualSourceConfig) else s.endpoints
    )
    before = entries[i]
    entries[i] = before.model_copy(update=update)
    field = "resources" if isinstance(s, ManualSourceConfig) else "endpoints"
    sources[si] = s.model_copy(update={field: entries})
    return before, entries[i]


def _delete_many(
    sources: list[object], skip: set[str], targets: list[tuple[str, str, str]]
) -> tuple[list[object], BatchUndo]:
    """Delete the targets and the references to them; the undo restores everything."""
    undo = BatchUndo()
    gone = set(targets)
    forms: dict[str, set[str]] = {}  # owner source -> references that point at a target
    for kind, source, name in targets:
        f = _forms_of_manual(source, name) if kind == "manual" else _forms_of_site(source, name)
        for s in sources:
            if isinstance(s, ManualSourceConfig):
                forms.setdefault(s.name, set()).update(f(s.name))
    out: list[object] = []
    dependents: dict[tuple[str, str, str], list[Dependent]] = {t: [] for t in targets}

    def target_of(owner: str, ref: str) -> tuple[str, str, str] | None:
        local = ref.removeprefix(f"{owner}/")
        if "/" not in local and ("manual", owner, local) in gone:
            return ("manual", owner, local)
        src, _, rest = ref.partition("/")
        if rest.startswith("site:") and ("website", src, rest[5:]) in gone:
            return ("website", src, rest[5:])
        if ("manual", src, rest) in gone:
            return ("manual", src, rest)
        return None

    for si, s in enumerate(sources):
        if isinstance(s, ManualSourceConfig) and s.name not in skip:
            kept = []
            for i, r in enumerate(s.resources):
                if ("manual", s.name, r.name) in gone:
                    undo.manual.append(
                        DeletedManualResource(
                            source=s.name, source_zone=s.zone, index=i, resource=r
                        )
                    )
                    continue
                refs = refs_of(r)
                for kind, values in refs.items():
                    keep = []
                    for pos, ref in enumerate(values):
                        t = target_of(s.name, ref) if ref in forms.get(s.name, ()) else None
                        if t is None:
                            keep.append(ref)
                        else:
                            dependents[t].append(
                                Dependent(
                                    source=s.name, name=r.name, ref=ref, type=kind, position=pos
                                )
                            )
                    refs[kind] = keep
                kept.append(with_refs(r, refs))
            out.append(s.model_copy(update={"resources": kept}))
        elif isinstance(s, ProbeSourceConfig) and s.name not in skip:
            endpoints = []
            deleted = []
            for i, e in enumerate(s.endpoints):
                if ("website", s.name, e.name) in gone:
                    deleted.append(
                        DeletedWebsite(source=s.name, source_zone=s.zone, index=i, endpoint=e)
                    )
                else:
                    endpoints.append(e)
            # A probe source needs an endpoint: the last one takes the source with it, and
            # an undo puts the source back at its place.
            if endpoints:
                out.append(s.model_copy(update={"endpoints": endpoints}))
            else:
                deleted = [d.model_copy(update={"source_index": si}) for d in deleted]
            undo.websites += deleted
        else:
            out.append(s)
    undo.manual = [
        d.model_copy(update={"dependents": dependents[("manual", d.source, d.resource.name)]})
        for d in undo.manual
    ]
    undo.websites = [
        d.model_copy(update={"dependents": dependents[("website", d.source, d.endpoint.name)]})
        for d in undo.websites
    ]
    return out, undo


@router.post("/batch", operation_id="batchInventory")
async def batch(body: BatchRequest, context: ContextDep, user: OperatorDep) -> BatchResult:
    """One action on many resources of the console, as one change; the answer undoes it."""
    if body.action in ("tag", "untag") and not body.tag:
        raise HTTPException(422, "Name the tag")
    result: dict[str, BatchResult] = {}

    def change(p: Preferences, _key: str | None) -> Changed:
        skip = taken_names(context)
        entries = _entries(p, skip)
        # The same item twice counts once.
        found = list({_item_key(i): i for i in body.items if _item_key(i) in entries}.values())
        skipped = [f"{i.source}/{i.name}" for i in body.items if _item_key(i) not in entries]
        sources: list[object] = list(p.sources)
        undo = BatchUndo()
        changed = 0
        if body.action == "delete":
            sources, undo = _delete_many(sources, skip, [_item_key(i) for i in found])
            changed = len(found)
        else:
            for item in found:
                at = entries[_item_key(item)]
                current = sources[at[0]]
                if not isinstance(current, (ManualSourceConfig, ProbeSourceConfig)):
                    raise TypeError(current)
                entry = (
                    current.resources[at[1]]
                    if isinstance(current, ManualSourceConfig)
                    else current.endpoints[at[1]]
                )
                if body.action == "zone":
                    if entry.zone == body.zone:
                        continue
                    undo.zones.append(ItemZone(item=item, zone=entry.zone))
                    _set_fields(sources, at, zone=body.zone)
                else:
                    tags = [t for t in entry.tags if t != body.tag]
                    if body.action == "tag":
                        tags.append(str(body.tag))
                    if tags == entry.tags:
                        continue
                    undo.tags.append(ItemTags(item=item, tags=entry.tags))
                    _set_fields(sources, at, tags=tags)
                changed += 1
        result["value"] = BatchResult(changed=changed, skipped=skipped, undo=undo)
        what = {
            "zone": f"moved to zone {body.zone or '(source default)'}",
            "tag": f"tagged {body.tag}",
            "untag": f"untagged {body.tag}",
            "delete": "deleted",
        }[body.action]
        names = ", ".join(f"{i.source}/{i.name}" for i in found)
        return Changed(_with_sources(p, sources), f"{changed} {what}: {names}"[:500])

    await apply_change(context, user, change)
    return result["value"]


@router.post("/batch/undo", operation_id="undoBatchInventory")
async def undo_batch(body: BatchUndo, context: ContextDep, user: OperatorDep) -> BatchResult:
    """Undo a bulk action: previous zones and tags back, deleted resources restored at
    their places with the references to them. What is gone since is skipped."""
    result: dict[str, BatchResult] = {}

    def change(p: Preferences, _key: str | None) -> Changed:
        skip = taken_names(context)
        sources: list[object] = list(p.sources)
        skipped: list[str] = []
        changed = 0
        entries = _entries(p, skip)
        for z in body.zones:
            if (at := entries.get(_item_key(z.item))) is None:
                skipped.append(f"{z.item.source}/{z.item.name}")
                continue
            _set_fields(sources, at, zone=z.zone)
            changed += 1
        for t in body.tags:
            if (at := entries.get(_item_key(t.item))) is None:
                skipped.append(f"{t.item.source}/{t.item.name}")
                continue
            _set_fields(sources, at, tags=t.tags)
            changed += 1
        p = _with_sources(p, sources)
        # Deleted resources: back at their places (in the order of their old places),
        # first all of them, then the references to them, in one pass.
        sources = list(p.sources)
        restored: list[DeletedManualResource] = []
        for d in sorted(body.manual, key=lambda d: (d.source, d.index)):
            pos = next(
                (k for k, x in enumerate(sources) if getattr(x, "name", None) == d.source), None
            )
            current = sources[pos] if pos is not None else None
            if d.source in skip or (
                current is not None and not isinstance(current, ManualSourceConfig)
            ):
                skipped.append(f"{d.source}/{d.resource.name}")
                continue
            if pos is not None and isinstance(current, ManualSourceConfig):
                if d.resource.name in {r.name for r in current.resources}:
                    skipped.append(f"{d.source}/{d.resource.name}")
                    continue
                resources = list(current.resources)
                resources.insert(min(d.index, len(resources)), d.resource)
                sources[pos] = current.model_copy(update={"resources": resources})
            else:
                new = ManualSourceConfig(
                    kind="manual", name=d.source, zone=d.source_zone, resources=[d.resource]
                )
                sources.insert(
                    len(sources) if d.source_index is None else min(d.source_index, len(sources)),
                    new,
                )
            restored.append(d)
        sites: list[DeletedWebsite] = []
        order = sorted(
            body.websites,
            key=lambda d: (
                d.source_index if d.source_index is not None else 10**9,
                d.source,
                d.index,
            ),
        )
        for w in order:
            pos = next(
                (k for k, x in enumerate(sources) if getattr(x, "name", None) == w.source), None
            )
            site = sources[pos] if pos is not None else None
            if w.source in skip or (site is not None and not isinstance(site, ProbeSourceConfig)):
                skipped.append(f"{w.source}/{w.endpoint.name}")
                continue
            if pos is not None and isinstance(site, ProbeSourceConfig):
                if w.endpoint.name in {e.name for e in site.endpoints}:
                    skipped.append(f"{w.source}/{w.endpoint.name}")
                    continue
                endpoints = list(site.endpoints)
                endpoints.insert(min(w.index, len(endpoints)), w.endpoint)
                sources[pos] = site.model_copy(update={"endpoints": endpoints})
            else:
                new_site = ProbeSourceConfig(
                    kind="probe", name=w.source, zone=w.source_zone, endpoints=[w.endpoint]
                )
                sources.insert(
                    len(sources) if w.source_index is None else min(w.source_index, len(sources)),
                    new_site,
                )
            sites.append(w)
        changed += len(restored) + len(sites)
        # Own references to resources that are gone since are left out.
        back = {(d.source, d.resource.name) for d in restored}
        present: dict[str, set[str]] = {
            s.name: {r.name for r in s.resources}
            for s in sources
            if isinstance(s, ManualSourceConfig)
        }
        cleaned: list[object] = []
        for s in sources:
            if (
                isinstance(s, ManualSourceConfig)
                and s.name not in skip
                and s.name in {n for n, _ in back}
            ):
                resources = [
                    _without_refs(r, _gone_refs(r, s.name, present[s.name]))
                    if (s.name, r.name) in back
                    else r
                    for r in s.resources
                ]
                s = s.model_copy(update={"resources": resources})
            cleaned.append(s)
        # References come back only to what was restored here.
        dependents: list[Dependent] = []
        for d in restored:
            _check_refs(d.dependents, _forms_of_manual(d.source, d.resource.name))
            dependents += d.dependents
        for w in sites:
            _check_refs(w.dependents, _forms_of_site(w.source, w.endpoint.name))
            dependents += w.dependents
        sources = _put_back(cleaned, skip, dependents)
        result["value"] = BatchResult(changed=changed, skipped=skipped, undo=BatchUndo())
        return Changed(_with_sources(p, sources), f"bulk action undone: {changed} restored")

    await apply_change(context, user, change)
    return result["value"]
