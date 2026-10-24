"""What if, rehearsals and scenarios on the own inventory (ADR 0028).

What if only reads the dependency graph. A rehearsal lays simulated statuses over
resources; the infrastructure is never touched, and everything it shows is marked
simulated. One rehearsal at a time; everything in the user's area."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus3d.api import scope as area
from nexus3d.api.context import AppContext, ContextDep, SessionDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import CurrentUser, OperatorDep, UserDep
from nexus3d.api.v1.changes import Changed, apply_change
from nexus3d.audit.log import record
from nexus3d.config import MAX_SCENARIOS, NAME, ScenarioConfig
from nexus3d.domain import AuditAction, AuditOutcome, Status
from nexus3d.incidents.detection import load_graph
from nexus3d.inventory.models import ResourceRow, SourceRow
from nexus3d.preferences import store
from nexus3d.preferences.store import Preferences
from nexus3d.rehearsal.impact import affected
from nexus3d.rehearsal.player import BusyError, Player, Running, Step

router = APIRouter(tags=["rehearsals"], responses=PROBLEM_RESPONSES)

ScenarioName = Annotated[str, Path(pattern=NAME)]


class AffectedView(BaseModel):
    id: uuid.UUID
    name: str
    type: str
    zone: str | None
    distance: int
    """1: depends on it directly."""
    via: str | None
    """The resource on the way there, by name."""


class WhatIfView(BaseModel):
    resource_id: uuid.UUID
    name: str
    affected: list[AffectedView]
    truncated: bool


class RehearsalView(BaseModel):
    running: bool
    name: str | None = None
    title: str | None = None
    actor: str | None = None
    started_at: datetime | None = None
    ends_at: datetime | None = None
    steps: int = 0
    done: int = 0


class RehearseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    minutes: int = Field(default=10, ge=1, le=60)
    status: Literal["down", "degraded"] = "down"


class ScenariosInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenarios: list[ScenarioConfig] = Field(max_length=MAX_SCENARIOS)


def _player(context: AppContext) -> Player:
    if context.rehearsal is None:
        raise HTTPException(404, "Simulation is not available")
    return context.rehearsal


def _visible_resource(session: Session, user: CurrentUser, resource_id: uuid.UUID) -> ResourceRow:
    row = session.get(ResourceRow, resource_id)
    visible = area.visible_ids(session, user)
    if row is None or row.removed_at is not None or (visible is not None and row.id not in visible):
        raise HTTPException(404, "No such resource")
    return row


def _view(player: Player, visible: set[uuid.UUID] | None = None) -> RehearsalView:
    """The running rehearsal; for a scoped user, without its names unless every
    resource it touches is in the user's area (ADR 0020)."""
    running = player.running
    if running is None:
        return RehearsalView(running=False)
    shown = _covers(running, visible)
    return RehearsalView(
        running=True,
        name=running.name if shown else None,
        title=running.title if shown else "A rehearsal",
        actor=running.actor if shown else None,
        started_at=running.started_at,
        ends_at=running.ends_at,
        steps=len(running.steps),
        done=running.done,
    )


def _covers(running: Running, visible: set[uuid.UUID] | None) -> bool:
    return visible is None or all(s.resource_id in visible for s in running.steps)


def _audit(session: Session, context: AppContext, user: CurrentUser, detail: str) -> None:
    record(
        session,
        at=context.clock.now(),
        actor=user.username,
        action=AuditAction.SIMULATION_CHANGED,
        outcome=AuditOutcome.SUCCESS,
        detail=detail[:1000],
    )
    session.commit()


@router.post("/whatif/{resource_id}", operation_id="whatIf")
def what_if(
    resource_id: uuid.UUID, session: SessionDep, context: ContextDep, user: UserDep
) -> WhatIfView:
    """Everything that depends on the resource, directly or through others, in the
    user's area. Reads only."""
    row = _visible_resource(session, user, resource_id)
    visible = area.visible_ids(session, user)
    found, truncated = affected(load_graph(session), row.id, visible)
    rows = {
        r.id: r
        for r in session.scalars(
            select(ResourceRow).where(ResourceRow.id.in_([a.resource_id for a in found]))
        )
    }
    return WhatIfView(
        resource_id=row.id,
        name=row.name,
        affected=[
            AffectedView(
                id=a.resource_id,
                name=rows[a.resource_id].name,
                type=rows[a.resource_id].type.value,
                zone=rows[a.resource_id].zone,
                distance=a.distance,
                via=rows[a.via].name if a.via in rows else None,
            )
            for a in found
            if a.resource_id in rows and rows[a.resource_id].removed_at is None
        ],
        truncated=truncated,
    )


@router.get("/rehearsal", operation_id="getRehearsal")
def get_rehearsal(session: SessionDep, context: ContextDep, user: UserDep) -> RehearsalView:
    """Whether a rehearsal runs: everyone sees that it does (its statuses are marked
    simulated); what it is about only where it stays in the user's area."""
    return _view(_player(context), area.visible_ids(session, user))


@router.post(
    "/rehearsal/resource/{resource_id}",
    operation_id="rehearseFailure",
    status_code=status.HTTP_201_CREATED,
)
async def rehearse_failure(
    resource_id: uuid.UUID,
    body: RehearseInput,
    session: SessionDep,
    context: ContextDep,
    user: OperatorDep,
) -> RehearsalView:
    """The resource fails, simulated, for some minutes (or until stopped)."""
    player = _player(context)
    row = _visible_resource(session, user, resource_id)
    detail = f"rehearsal: {body.status} for {body.minutes} min"
    step = Step(0, row.id, Status(body.status), detail)
    session.rollback()
    try:
        await player.start(
            name="what-if",
            title=f"{row.name} {body.status}",
            actor=user.username,
            steps=[step],
            duration=body.minutes * 60,
        )
    except BusyError:
        raise HTTPException(409, "A rehearsal runs already: stop it first") from None
    _audit(session, context, user, f"rehearsal of {row.name} {body.status} for {body.minutes} min")
    return _view(player)


def _references(session: Session, user: CurrentUser) -> dict[str, uuid.UUID]:
    """``source/external id`` of every present resource in the user's area."""
    visible = area.visible_ids(session, user)
    rows = session.execute(
        select(SourceRow.name, ResourceRow.external_id, ResourceRow.id)
        .join(SourceRow, SourceRow.id == ResourceRow.source_id)
        .where(ResourceRow.removed_at.is_(None))
    )
    return {f"{s}/{e}": rid for s, e, rid in rows if visible is None or rid in visible}


def _resolve(session: Session, user: CurrentUser, scenario: ScenarioConfig) -> list[Step]:
    """The steps with their resources, all in the user's area (422 otherwise)."""
    by_ref = _references(session, user)
    missing = [s.resource for s in scenario.steps if s.resource not in by_ref]
    if missing:
        raise HTTPException(
            422, f"Not in the inventory or not in your area: {', '.join(sorted(set(missing)))}"
        )
    return [
        Step(s.at, by_ref[s.resource], Status(s.status), s.detail or f"scenario {scenario.title}")
        for s in scenario.steps
    ]


def _yours(scenario: ScenarioConfig, by_ref: dict[str, uuid.UUID]) -> bool:
    return all(s.resource in by_ref for s in scenario.steps)


@router.post(
    "/rehearsal/scenarios/{name}",
    operation_id="startScenario",
    status_code=status.HTTP_201_CREATED,
)
async def start_scenario(
    name: ScenarioName, session: SessionDep, context: ContextDep, user: OperatorDep
) -> RehearsalView:
    """Play a scenario: its steps at their times, everything cleared at its end."""
    player = _player(context)
    scenario = next((s for s in store.load(session).scenarios if s.name == name), None)
    if scenario is None:
        raise HTTPException(404, "No such scenario")
    steps = _resolve(session, user, scenario)
    session.rollback()
    try:
        await player.start(
            name=scenario.name,
            title=scenario.title,
            actor=user.username,
            steps=steps,
            duration=scenario.duration,
        )
    except BusyError:
        raise HTTPException(409, "A rehearsal runs already: stop it first") from None
    _audit(session, context, user, f"scenario {scenario.name} started")
    return _view(player)


@router.post("/rehearsal/stop", operation_id="stopRehearsal")
async def stop_rehearsal(
    session: SessionDep, context: ContextDep, user: OperatorDep
) -> RehearsalView:
    """Clear every simulated status at once."""
    player = _player(context)
    visible = area.visible_ids(session, user)
    running = player.running
    if running is not None and not _covers(running, visible):
        raise HTTPException(403, "This rehearsal includes resources outside your area")
    session.rollback()
    if await player.stop(f"stopped by {user.username}"):
        _audit(session, context, user, "rehearsal stopped")
    return _view(player, visible)


@router.get("/scenarios", operation_id="listScenarios")
def list_scenarios(session: SessionDep, context: ContextDep, user: UserDep) -> list[ScenarioConfig]:
    """The scenarios; for a scoped user only those within the user's area."""
    _player(context)
    scenarios = list(store.load(session).scenarios)
    if user.everything:
        return scenarios
    by_ref = _references(session, user)
    return [s for s in scenarios if _yours(s, by_ref)]


@router.put("/scenarios", operation_id="setScenarios")
async def set_scenarios(
    body: ScenariosInput, session: SessionDep, context: ContextDep, user: OperatorDep
) -> list[ScenarioConfig]:
    """Replace the scenarios the user sees. A scoped operator names only resources of
    their area; the scenarios outside it stay as they are."""
    _player(context)
    kept: list[ScenarioConfig] = []
    if not user.everything:
        by_ref = _references(session, user)
        for scenario in body.scenarios:
            _resolve(session, user, scenario)
        kept = [s for s in store.load(session).scenarios if not _yours(s, by_ref)]
        if {s.name for s in kept} & {s.name for s in body.scenarios}:
            raise HTTPException(409, "A scenario outside your area has that name")
        if len(kept) + len(body.scenarios) > MAX_SCENARIOS:
            raise HTTPException(422, f"At most {MAX_SCENARIOS} scenarios")
    session.rollback()
    scenarios = [*kept, *body.scenarios]

    def change(p: Preferences, _key: str | None) -> Changed:
        names = ", ".join(s.name for s in body.scenarios) or "none"
        return Changed(p.model_copy(update={"scenarios": scenarios}), f"scenarios: {names}")

    await apply_change(context, user, change)
    session.expire_all()
    return list_scenarios(session, context, user)
