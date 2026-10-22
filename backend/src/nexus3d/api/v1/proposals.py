"""Inventory proposals from a description (ADR 0024): ask the AI assistant for a
proposal, preview what the server accepts, apply it as one change, undo it."""

import uuid
from dataclasses import asdict
from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from nexus3d.api import scope as area
from nexus3d.api.context import AppContext, ContextDep, SessionDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import CurrentUser, OperatorDep
from nexus3d.api.v1.changes import AREA, Changed, apply_change, guard_area, taken_names
from nexus3d.api.v1.manage import _free
from nexus3d.audit.log import record
from nexus3d.config import ManualSourceConfig
from nexus3d.domain import AuditAction, AuditOutcome
from nexus3d.inventory.models import ResourceRow, SourceRow
from nexus3d.llm import LLMError
from nexus3d.preferences import store
from nexus3d.preferences.store import Preferences
from nexus3d.preferences.zones import zone_names
from nexus3d.proposals.ask import MAX_DESCRIPTION, Known, ask
from nexus3d.proposals.check import Added, Existing, Outcome, check
from nexus3d.proposals.models import ProposalRow, ProposalState

router = APIRouter(prefix="/proposals", tags=["proposals"], responses=PROBLEM_RESPONSES)

DAILY_LIMIT = 30
"""Proposals per account in 24 hours."""
VALID_FOR = timedelta(hours=1)


class ProposalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: Annotated[str, Field(min_length=1, max_length=MAX_DESCRIPTION)]


class OperationView(BaseModel):
    op: dict[str, Any]
    """The operation as the model proposed it (only the known fields)."""
    label: str
    accepted: bool
    reason: str | None
    """Why the server refuses it."""
    notes: list[str]
    """What was left out, e.g. an address that is not in the description."""


class ProposalView(BaseModel):
    id: uuid.UUID
    state: ProposalState
    operations: list[OperationView]
    notes: list[str]
    """The model's own remarks (untrusted text, shown as such)."""
    model: str
    input_tokens: int
    output_tokens: int


class Inventory:
    """What the user can see, as the model and the check are told about it."""

    def __init__(self, session: Session, context: AppContext, user: CurrentUser) -> None:
        p = store.load(session)
        taken = taken_names(context)
        self.writable = [
            s.name for s in p.sources if isinstance(s, ManualSourceConfig) and s.name not in taken
        ]
        visible = area.visible_ids(session, user)
        query = (
            select(ResourceRow, SourceRow.name)
            .join(SourceRow, SourceRow.id == ResourceRow.source_id)
            .where(ResourceRow.removed_at.is_(None))
            .order_by(ResourceRow.name, ResourceRow.id)
        )
        rows = [(r, s) for r, s in session.execute(query) if visible is None or r.id in visible]
        self.known: list[Known] = []
        self.existing: list[Existing] = []
        for i, (row, source) in enumerate(rows, start=1):
            hand = (source, row.external_id) if source in self.writable else None
            ref = f"r{i}"
            self.known.append(Known(ref, row.name, row.type.value, row.zone, hand is not None))
            self.existing.append(
                Existing(ref=ref, name=row.name, reference=f"{source}/{row.external_id}", hand=hand)
            )
        zones = {z.name for z in p.zones} | set(zone_names(p)) | {r.zone for r, _ in rows if r.zone}
        self.zones = sorted(z for z in zones if user.sees_zone(z))


def _guard(session: Session, user: CurrentUser) -> Any:
    def guard(before: Preferences, after: Preferences) -> str | None:
        if user.zones is None:
            return None
        try:
            guard_area(session, user.zones, before, after)
        except HTTPException:
            return AREA
        return None

    return guard


def _check(
    session: Session, context: AppContext, user: CurrentUser, row: ProposalRow, p: Preferences
) -> Outcome:
    inventory = Inventory(session, context, user)
    return check(
        row.operations,
        description=row.description,
        preferences=p,
        existing=inventory.existing,
        writable=inventory.writable,
        new_source=_free("inventory", context, p),
        guard=_guard(session, user),
    )


def _view(row: ProposalRow, outcome: Outcome) -> ProposalView:
    return ProposalView(
        id=row.id,
        state=row.state,
        operations=[
            OperationView(
                op=c.op, label=c.label, accepted=c.accepted, reason=c.reason, notes=c.notes
            )
            for c in outcome.checked
        ],
        notes=row.notes,
        model=row.model,
        input_tokens=row.input_tokens,
        output_tokens=row.output_tokens,
    )


def _audit(session: Session, context: AppContext, user: CurrentUser, detail: str) -> None:
    record(
        session,
        at=context.clock.now(),
        actor=user.username,
        action=AuditAction.PROPOSAL,
        outcome=AuditOutcome.SUCCESS,
        detail=detail[:1000],
    )


@router.post("", operation_id="propose", status_code=status.HTTP_201_CREATED)
async def propose(
    body: ProposalRequest, session: SessionDep, context: ContextDep, user: OperatorDep
) -> ProposalView:
    """Ask the AI assistant for a proposal and check it. Nothing is changed."""
    provider = context.diagnosis.assistant
    if provider is None:
        raise HTTPException(409, "No AI assistant is configured (Settings → AI)")
    since = context.clock.now() - timedelta(hours=24)
    count = session.scalar(
        select(func.count())
        .select_from(ProposalRow)
        .where(ProposalRow.user_id == uuid.UUID(user.id), ProposalRow.created_at >= since)
    )
    if (count or 0) >= DAILY_LIMIT:
        raise HTTPException(429, f"At most {DAILY_LIMIT} proposals a day")
    inventory = Inventory(session, context, user)
    session.rollback()  # no transaction held open during the model call
    try:
        answer = await ask(provider, body.description, inventory.known, inventory.zones)
    except LLMError as exc:
        raise HTTPException(502, f"The AI assistant failed ({exc.failure.value})") from None
    row = ProposalRow(
        user_id=uuid.UUID(user.id),
        created_at=context.clock.now(),
        description=body.description,
        operations=[op if isinstance(op, dict) else {} for op in answer.operations],
        accepted=[],
        notes=answer.notes,
        state=ProposalState.OPEN,
        model=(answer.model or provider.disclosure.model)[:200],
        input_tokens=answer.usage.input_tokens,
        output_tokens=answer.usage.output_tokens,
    )
    outcome = _check(session, context, user, row, store.load(session))
    row.accepted = [c.accepted for c in outcome.checked]
    session.add(row)
    accepted = sum(row.accepted)
    _audit(
        session,
        context,
        user,
        f"proposal asked for: {accepted} of {len(row.accepted)} operations accepted "
        f"({row.input_tokens}/{row.output_tokens} tokens)",
    )
    session.flush()
    view = _view(row, outcome)
    session.commit()
    return view


def _own(session: Session, user: CurrentUser, proposal_id: uuid.UUID) -> ProposalRow:
    row = session.get(ProposalRow, proposal_id)
    if row is None or row.user_id != uuid.UUID(user.id):
        raise HTTPException(404, "No such proposal")
    return row


@router.post("/{proposal_id}/apply", operation_id="applyProposal")
async def apply_proposal(
    proposal_id: uuid.UUID, session: SessionDep, context: ContextDep, user: OperatorDep
) -> ProposalView:
    """Apply the accepted operations as one change, if the server still accepts exactly
    those (otherwise ask again)."""
    row = _own(session, user, proposal_id)
    if row.state is not ProposalState.OPEN:
        raise HTTPException(409, "This proposal was applied already")
    if context.clock.now() - row.created_at > VALID_FOR:
        raise HTTPException(409, "This proposal is older than an hour: ask again")
    if not any(row.accepted):
        raise HTTPException(422, "Nothing in this proposal can be applied")
    result: dict[str, Outcome] = {}

    def change(p: Preferences, _key: str | None) -> Changed:
        with context.session_factory() as fresh:
            outcome = _check(fresh, context, user, row, p)
        if [c.accepted for c in outcome.checked] != row.accepted:
            raise HTTPException(409, "The inventory changed since the preview: ask again")
        result["outcome"] = outcome
        labels = [c.label for c in outcome.checked if c.accepted]
        return Changed(outcome.preferences, f"proposal applied: {'; '.join(labels)}"[:500])

    await apply_change(context, user, change)
    outcome = result["outcome"]
    row.state = ProposalState.APPLIED
    row.applied_at = context.clock.now()
    row.added = asdict(outcome.added)
    _audit(session, context, user, f"proposal applied: {sum(row.accepted)} operations")
    view = _view(row, outcome)
    session.commit()
    return view


def _undo(p: Preferences, added: Added, taken: set[str]) -> Preferences:
    """``p`` without what the proposal added, where it is still as it was added."""
    sources: list[Any] = []
    for source in p.sources:
        if not isinstance(source, ManualSourceConfig) or source.name in taken:
            sources.append(source)
            continue
        resources = []
        for r in source.resources:
            if (source.name, r.name) in added.resources:
                continue
            update: dict[str, Any] = {}
            for s, name, kind, ref in added.relations:
                if (s, name) != (source.name, r.name):
                    continue
                if kind == "runs_on" and r.runs_on == ref:
                    update["runs_on"] = None
                elif kind != "runs_on":
                    update[kind] = [v for v in getattr(r, kind) if v != ref]
            for s, name, old, new in added.moves:
                if (s, name) == (source.name, r.name) and r.zone == new:
                    update["zone"] = old
            resources.append(r.model_copy(update=update) if update else r)
        if source.name == added.created_source and not resources:
            continue
        sources.append(source.model_copy(update={"resources": resources}))
    p = p.model_copy(update={"sources": sources})
    used = set(zone_names(p)) | {z.parent for z in p.zones if z.parent}
    zones = [z for z in p.zones if z.name not in added.zones or z.name in used]
    return p.model_copy(update={"zones": zones})


@router.post("/{proposal_id}/undo", operation_id="undoProposal")
async def undo_proposal(
    proposal_id: uuid.UUID, session: SessionDep, context: ContextDep, user: OperatorDep
) -> ProposalView:
    """Take back what the proposal added, where it is unchanged since."""
    row = _own(session, user, proposal_id)
    if row.state is not ProposalState.APPLIED or row.added is None:
        raise HTTPException(409, "This proposal is not applied")
    data = row.added
    added = Added(
        zones=list(data.get("zones", [])),
        resources=[tuple(r) for r in data.get("resources", [])],
        relations=[tuple(r) for r in data.get("relations", [])],
        moves=[tuple(m) for m in data.get("moves", [])],
        created_source=data.get("created_source"),
    )

    def change(p: Preferences, _key: str | None) -> Changed:
        return Changed(_undo(p, added, taken_names(context)), "proposal undone")

    await apply_change(context, user, change)
    row.state = ProposalState.UNDONE
    _audit(session, context, user, "proposal undone")
    with context.session_factory() as fresh:
        outcome = _check(fresh, context, user, row, store.load(fresh))
    view = _view(row, outcome)
    session.commit()
    return view
