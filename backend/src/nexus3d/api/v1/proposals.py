"""Inventory proposals from a description (ADR 0024): ask the AI assistant for a
proposal, preview what the server accepts, apply it as one change, undo it."""

import hashlib
import json
import uuid
from collections.abc import Mapping
from dataclasses import asdict
from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from nexus3d.api import scope as area
from nexus3d.api.assistant import require_assistant
from nexus3d.api.context import AppContext, ContextDep, SessionDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import CurrentUser, OperatorDep
from nexus3d.api.v1.changes import (
    AREA,
    Changed,
    apply_change,
    guard_area,
    taken_names,
    zones_in_use,
)
from nexus3d.api.v1.manage import _free
from nexus3d.audit.log import record
from nexus3d.auth.mfa import claim
from nexus3d.config import ManualResource, ManualSourceConfig
from nexus3d.domain import AuditAction, AuditOutcome
from nexus3d.inventory.models import ResourceRow, SourceRow
from nexus3d.llm import LLMError, LLMProvider
from nexus3d.preferences import store
from nexus3d.preferences.store import Preferences
from nexus3d.preferences.zones import zone_names
from nexus3d.proposals.ask import MAX_DESCRIPTION, Known, ask
from nexus3d.proposals.check import Added, Existing, Outcome, check
from nexus3d.proposals.models import ProposalRow, ProposalState

router = APIRouter(prefix="/proposals", tags=["proposals"], responses=PROBLEM_RESPONSES)

DAILY_LIMIT = 30
"""Proposals per account in 24 hours, failed ones included."""
VALID_FOR = timedelta(hours=1)
CHANGED = "The inventory changed since the preview: ask again"


class ProposalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: Annotated[str, Field(min_length=1, max_length=MAX_DESCRIPTION)]


class OperationView(BaseModel):
    op: dict[str, Any]
    """The operation as the model proposed it (only the known fields)."""
    label: str
    """What it does, with the address it checks and every relation it writes."""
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
    kept: list[str] = []
    """After Undo: what stayed because it changed since or something else needs it."""
    stale: bool = False
    """Open, but the inventory changed since the preview: applying would refuse."""


class Inventory:
    """What the user can see, as the model and the check are told about it. ``refs``
    (stored with a proposal) keeps each reference on the resource it named; resources
    that are new since get references the model never saw."""

    def __init__(
        self,
        session: Session,
        context: AppContext,
        user: CurrentUser,
        refs: Mapping[str, str] | None = None,
    ) -> None:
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
        by_key = {key: ref for ref, key in (refs or {}).items()}
        self.refs: dict[str, str] = {}
        self.known: list[Known] = []
        self.existing: list[Existing] = []
        for i, (row, source) in enumerate(rows, start=1):
            key = f"{source}/{row.external_id}"
            ref = by_key.get(key, f"new{i}") if refs is not None else f"r{i}"
            self.refs[ref] = key
            hand = (source, row.external_id) if source in self.writable else None
            self.known.append(Known(ref, row.name, row.type.value, row.zone, hand is not None))
            self.existing.append(Existing(ref=ref, name=row.name, reference=key, hand=hand))
        zones = {z.name for z in p.zones} | set(zone_names(p)) | {r.zone for r, _ in rows if r.zone}
        self.zones = sorted(z for z in zones if user.sees_zone(z))
        # A scoped user may not declare a zone that exists (it would hand over its content).
        self.taken_zones = zones_in_use(session, p) if user.zones is not None else set()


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
    session: Session,
    context: AppContext,
    user: CurrentUser,
    proposal: "Asked",
    p: Preferences,
    refs: Mapping[str, str] | None,
) -> Outcome:
    inventory = Inventory(session, context, user, refs)
    return check(
        proposal.operations,
        description=proposal.description,
        preferences=p,
        existing=inventory.existing,
        writable=inventory.writable,
        new_source=_free("inventory", context, p),
        guard=_guard(session, user),
        taken_zones=inventory.taken_zones,
    )


class Asked:
    """What a proposal holds that the check needs, read once from its row."""

    def __init__(self, row: ProposalRow) -> None:
        self.id = row.id
        self.description = row.description
        self.operations = list(row.operations)
        self.refs = dict(row.refs)
        self.fingerprint = row.fingerprint
        self.added = row.added


def fingerprint(outcome: Outcome) -> str:
    """What the preview showed and what applying would write."""
    shown = [(c.accepted, c.label, c.reason, c.notes) for c in outcome.checked]
    data = json.dumps([shown, asdict(outcome.added)], sort_keys=True, default=str)
    return hashlib.sha256(data.encode()).hexdigest()


def _shown(outcome: Outcome) -> list[dict[str, Any]]:
    return [
        {"op": c.op, "label": c.label, "accepted": c.accepted, "reason": c.reason, "notes": c.notes}
        for c in outcome.checked
    ]


def _view(
    row: ProposalRow,
    outcome: Outcome | None,
    kept: list[str] | None = None,
    *,
    stale: bool = False,
) -> ProposalView:
    operations = (
        [
            OperationView(
                op=c.op, label=c.label, accepted=c.accepted, reason=c.reason, notes=c.notes
            )
            for c in outcome.checked
        ]
        if outcome
        else [OperationView.model_validate(o) for o in row.shown if isinstance(o, dict)]
    )
    return ProposalView(
        id=row.id,
        state=row.state,
        stale=stale,
        operations=operations,
        notes=row.notes,
        model=row.model,
        input_tokens=row.input_tokens,
        output_tokens=row.output_tokens,
        kept=kept or [],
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


def _reserve(
    session: Session, context: AppContext, user: CurrentUser, description: str
) -> ProposalRow:
    """Count and claim one of the day's proposals before the model is asked. No await
    between counting and inserting: concurrent requests cannot all pass the count."""
    since = context.clock.now() - timedelta(hours=24)
    count = session.scalar(
        select(func.count())
        .select_from(ProposalRow)
        .where(ProposalRow.user_id == uuid.UUID(user.id), ProposalRow.created_at >= since)
    )
    if (count or 0) >= DAILY_LIMIT:
        raise HTTPException(429, f"At most {DAILY_LIMIT} proposals a day")
    row = ProposalRow(
        user_id=uuid.UUID(user.id),
        created_at=context.clock.now(),
        description=description,
        operations=[],
        accepted=[],
        notes=[],
        state=ProposalState.ASKING,
        model="",
        input_tokens=0,
        output_tokens=0,
        refs={},
        fingerprint="",
    )
    session.add(row)
    session.commit()
    return row


@router.post("", operation_id="propose", status_code=status.HTTP_201_CREATED)
async def propose(
    body: ProposalRequest, session: SessionDep, context: ContextDep, user: OperatorDep
) -> ProposalView:
    """Ask the AI assistant for a proposal and check it. Nothing is changed."""
    return await make_proposal(session, context, user, body.description)


def _fit(description: str) -> str:
    """At most ``MAX_DESCRIPTION`` characters, cut after a line break so no word (an
    address) is cut into another valid one."""
    if len(description) <= MAX_DESCRIPTION:
        return description
    tail = description[-MAX_DESCRIPTION:]
    return tail.split("\n", 1)[1] if "\n" in tail else ""


async def make_proposal(
    session: Session,
    context: AppContext,
    user: CurrentUser,
    description: str,
    *,
    provider: LLMProvider | None = None,
) -> ProposalView:
    """A checked proposal from the user's own words (also for the chat, ADR 0026, with
    the provider its answer came from). HTTPException when there is no assistant, the
    day's proposals are used up or the model fails."""
    current = require_assistant(context)
    provider = provider or current
    description = _fit(description)
    inventory = Inventory(session, context, user)
    notes = store.load(session).assistant_notes
    row = _reserve(session, context, user, description)
    try:
        answer = await ask(provider, description, inventory.known, inventory.zones, notes)
    except LLMError as exc:
        row.state = ProposalState.FAILED
        row.model = (exc.model or provider.disclosure.model)[:200]
        row.input_tokens, row.output_tokens = exc.usage.input_tokens, exc.usage.output_tokens
        _audit(session, context, user, f"proposal failed: {exc.failure.value}")
        session.commit()
        raise HTTPException(502, f"The AI assistant failed ({exc.failure.value})") from None
    except BaseException:
        # Cancelled or broken: the reserved proposal must not stay "asking".
        row.state = ProposalState.FAILED
        session.commit()
        raise
    row.operations = answer.operations
    row.notes = answer.notes
    row.refs = inventory.refs
    row.model = (answer.model or provider.disclosure.model)[:200]
    row.input_tokens = answer.usage.input_tokens
    row.output_tokens = answer.usage.output_tokens
    outcome = _check(session, context, user, Asked(row), store.load(session), row.refs)
    row.accepted = [c.accepted for c in outcome.checked]
    row.shown = _shown(outcome)
    row.fingerprint = fingerprint(outcome)
    row.state = ProposalState.OPEN
    _audit(
        session,
        context,
        user,
        f"proposal asked for: {sum(row.accepted)} of {len(row.accepted)} operations accepted "
        f"({row.input_tokens}/{row.output_tokens} tokens)",
    )
    session.flush()
    view = _view(row, outcome)
    session.commit()
    return view


@router.get("/{proposal_id}", operation_id="getProposal")
def get_proposal(
    proposal_id: uuid.UUID, session: SessionDep, context: ContextDep, user: OperatorDep
) -> ProposalView:
    """A proposal as its preview showed it, and whether it can still be applied."""
    row = _own(session, user, proposal_id)
    stale = False
    if row.state is ProposalState.OPEN:
        outcome = _check(session, context, user, Asked(row), store.load(session), row.refs)
        stale = fingerprint(outcome) != row.fingerprint or (
            context.clock.now() - row.created_at > VALID_FOR
        )
    hidden = _outside(session, user, row)
    view = _view(row, None, stale=stale)
    session.rollback()  # the check reads only
    for operation in view.operations:
        if _refs_in(operation.op) & hidden:
            # The area shrank since: names outside it are not shown again.
            operation.label = "A change that names resources outside your area"
            operation.op, operation.notes = {}, []
    return view


def _refs_in(op: Mapping[str, Any]) -> set[str]:
    out: set[str] = set()
    for value in op.values():
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, str):
                out.add(item)
    return out


def _outside(session: Session, user: CurrentUser, row: ProposalRow) -> set[str]:
    """The proposal's references to resources the user no longer sees."""
    if user.zones is None:
        return set()
    visible = area.visible_ids(session, user) or set()
    keys = {
        f"{name}/{external}": rid
        for name, external, rid in session.execute(
            select(SourceRow.name, ResourceRow.external_id, ResourceRow.id).join(
                SourceRow, SourceRow.id == ResourceRow.source_id
            )
        )
    }
    return {ref for ref, key in row.refs.items() if keys.get(key) not in visible}


def _own(session: Session, user: CurrentUser, proposal_id: uuid.UUID) -> ProposalRow:
    row = session.get(ProposalRow, proposal_id)
    if row is None or row.user_id != uuid.UUID(user.id):
        raise HTTPException(404, "No such proposal")
    return row


def _snapshots(p: Preferences, added: Added) -> dict[str, str]:
    """Each resource and zone the proposal added, as it was added: Undo removes only
    what is still exactly so."""
    out: dict[str, str] = {}
    for s in p.sources:
        if isinstance(s, ManualSourceConfig):
            for r in s.resources:
                if (s.name, r.name) in added.resources:
                    out[f"{s.name}/{r.name}"] = r.model_dump_json()
    for z in p.zones:
        if z.name in added.zones:
            out[f"zone:{z.name}"] = z.model_dump_json()
    return out


def _state_from(
    proposal_id: uuid.UUID, old: ProposalState, new: ProposalState, **values: Any
) -> Any:
    """Move the proposal's state inside the settings change's transaction: of two
    concurrent requests only one gets past it (the other rolls back)."""

    def also(session: Session) -> None:
        statement = (
            update(ProposalRow)
            .where(ProposalRow.id == proposal_id, ProposalRow.state == old)
            .values(state=new, **values)
        )
        if not claim(session, statement):
            raise HTTPException(409, f"This proposal is not {old.value} any more")

    return also


@router.post("/{proposal_id}/apply", operation_id="applyProposal")
async def apply_proposal(
    proposal_id: uuid.UUID, session: SessionDep, context: ContextDep, user: OperatorDep
) -> ProposalView:
    """Apply the accepted operations as one change, if the server would still write
    exactly what the preview showed (otherwise ask again)."""
    row = _own(session, user, proposal_id)
    if row.state is not ProposalState.OPEN:
        raise HTTPException(409, "This proposal is not open")
    if context.clock.now() - row.created_at > VALID_FOR:
        raise HTTPException(409, "This proposal is older than an hour: ask again")
    if not any(row.accepted):
        raise HTTPException(422, "Nothing in this proposal can be applied")
    asked = Asked(row)
    session.rollback()  # the change runs in its own transaction
    result: dict[str, Outcome] = {}

    def change(p: Preferences, _key: str | None) -> Changed:
        with context.session_factory() as fresh:
            outcome = _check(fresh, context, user, asked, p, asked.refs)
        if fingerprint(outcome) != asked.fingerprint:
            raise HTTPException(409, CHANGED)
        result["outcome"] = outcome
        added = {
            **asdict(outcome.added),
            "snapshots": _snapshots(outcome.preferences, outcome.added),
        }
        labels = [c.label for c in outcome.checked if c.accepted]
        return Changed(
            outcome.preferences,
            f"proposal applied: {'; '.join(labels)}"[:500],
            also=_state_from(
                asked.id,
                ProposalState.OPEN,
                ProposalState.APPLIED,
                applied_at=context.clock.now(),
                added=added,
            ),
        )

    await apply_change(context, user, change)
    session.expire_all()
    row = _own(session, user, proposal_id)
    _audit(session, context, user, f"proposal applied: {sum(row.accepted)} operations")
    view = _view(row, result["outcome"])
    session.commit()
    return view


_RELATIONS = ("depends_on", "connects_to", "member_of")


def _refers(r: ManualResource, source: str, target: tuple[str, str]) -> bool:
    """Whether ``r`` (in ``source``) refers to the resource ``target`` (source, name)."""
    names = {f"{target[0]}/{target[1]}"} | ({target[1]} if source == target[0] else set())
    values = [r.runs_on, *(v for kind in _RELATIONS for v in getattr(r, kind))]
    return any(v in names for v in values if v)


def undone(
    p: Preferences, added: Added, snapshots: Mapping[str, str], taken: set[str]
) -> tuple[Preferences, list[str]]:
    """``p`` without what the proposal added, where it is still exactly as added and
    nothing else needs it; what stays, by name."""
    kept: list[str] = []
    manual = [s for s in p.sources if isinstance(s, ManualSourceConfig) and s.name not in taken]
    current = {(s.name, r.name): r for s in manual for r in s.resources}
    gone = {
        key
        for key in added.resources
        if key in current and current[key].model_dump_json() == snapshots.get("/".join(key))
    }
    kept += sorted(key[1] for key in added.resources if key in current and key not in gone)
    while True:  # what something that stays still needs, stays too
        needed = {
            key
            for key in gone
            if any(
                _refers(r, s.name, key)
                for s in p.sources
                if isinstance(s, ManualSourceConfig)
                for r in s.resources
                if (s.name, r.name) not in gone
            )
        }
        if not needed:
            break
        gone -= needed
        kept += sorted(key[1] for key in needed)

    sources: list[Any] = []
    for source in p.sources:
        if not isinstance(source, ManualSourceConfig) or source.name in taken:
            sources.append(source)
            continue
        resources = []
        for r in source.resources:
            if (source.name, r.name) in gone:
                continue
            update_: dict[str, Any] = {}
            for s, name, kind, ref in added.relations:
                if (s, name) != (source.name, r.name):
                    continue
                if kind == "runs_on":
                    if update_.get("runs_on", r.runs_on) == ref:
                        update_["runs_on"] = None
                else:
                    update_[kind] = [v for v in update_.get(kind, getattr(r, kind)) if v != ref]
            for s, name, old, new in added.moves:
                if (s, name) == (source.name, r.name) and r.zone == new:
                    update_["zone"] = old
            resources.append(r.model_copy(update=update_) if update_ else r)
        if source.name == added.created_source and not resources:
            continue
        sources.append(source.model_copy(update={"resources": resources}))
    p = p.model_copy(update={"sources": sources})
    used = set(zone_names(p)) | {z.parent for z in p.zones if z.parent}
    zones = []
    for z in p.zones:
        if z.name not in added.zones:
            zones.append(z)
        elif z.name in used or z.model_dump_json() != snapshots.get(f"zone:{z.name}"):
            zones.append(z)
            kept.append(z.name)
    return p.model_copy(update={"zones": zones}), kept


@router.post("/{proposal_id}/undo", operation_id="undoProposal")
async def undo_proposal(
    proposal_id: uuid.UUID, session: SessionDep, context: ContextDep, user: OperatorDep
) -> ProposalView:
    """Take back what the proposal added, where it is unchanged since and nothing else
    needs it."""
    row = _own(session, user, proposal_id)
    if row.state is not ProposalState.APPLIED or row.added is None:
        raise HTTPException(409, "This proposal is not applied")
    asked = Asked(row)
    data = row.added
    added = Added(
        zones=list(data.get("zones", [])),
        resources=[tuple(r) for r in data.get("resources", [])],
        relations=[tuple(r) for r in data.get("relations", [])],
        moves=[tuple(m) for m in data.get("moves", [])],
        created_source=data.get("created_source"),
    )
    snapshots = dict(data.get("snapshots", {}))
    session.rollback()
    kept: list[str] = []

    def change(p: Preferences, _key: str | None) -> Changed:
        after, kept[:] = undone(p, added, snapshots, taken_names(context))
        return Changed(
            after,
            "proposal undone" + (f", kept {', '.join(kept)}"[:400] if kept else ""),
            also=_state_from(asked.id, ProposalState.APPLIED, ProposalState.UNDONE),
        )

    await apply_change(context, user, change)
    session.expire_all()
    row = _own(session, user, proposal_id)
    _audit(session, context, user, "proposal undone")
    session.commit()
    return _view(row, None, kept)
