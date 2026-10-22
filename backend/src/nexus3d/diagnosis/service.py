"""Diagnosis run lifecycle: queued -> running -> succeeded | failed | cancelled."""

import asyncio
import logging
import time
import uuid
from collections.abc import Sequence
from dataclasses import replace

from sqlalchemy import select

from nexus3d.audit.log import record
from nexus3d.db import SessionFactory, transaction
from nexus3d.diagnosis.assist import AssistOutcome, assist, check_top_cause
from nexus3d.diagnosis.models import DiagnosisRunRow
from nexus3d.diagnosis.report import Report, validate_report
from nexus3d.diagnosis.views import (
    AssistantView,
    EvidenceView,
    RunDetailView,
    RunView,
    ToolCallView,
)
from nexus3d.diagnosis.workflow import (
    Cancelled,
    Investigation,
    Target,
    build_scope,
    investigate,
    mentions_simulated,
    resolve_target,
)
from nexus3d.domain import AuditAction, AuditOutcome, RunState, TargetKind
from nexus3d.domain.clock import Clock
from nexus3d.incidents.queries import titles_for
from nexus3d.inventory.models import ResourceRow
from nexus3d.llm import LLMProvider
from nexus3d.tools import budget
from nexus3d.tools.models import EvidenceRow, ToolCallRow
from nexus3d.tools.registry import RunScope, ToolRegistry

log = logging.getLogger(__name__)

ACTIVE = (RunState.QUEUED, RunState.RUNNING)
MAX_ACTIVE_RUNS = 10
"""Queued plus running; further requests are refused until one finishes."""


class TooManyRunsError(Exception):
    pass


def _assistant(row: DiagnosisRunRow) -> AssistantView | None:
    if row.assistant is None:
        return None
    provider, _, model = row.assistant.partition(":")
    return AssistantView(
        provider=provider,
        model=model,
        served_by=row.assistant_model,
        failure=row.assistant_failure,
        turns=row.assistant_turns,
        input_tokens=row.assistant_input_tokens,
        output_tokens=row.assistant_output_tokens,
    )


def _shown(row: DiagnosisRunRow, zones: frozenset[str]) -> bool:
    """A run is shown to a user with a scope only if it could name nothing else
    (ADR 0020): it was started inside an area that lies within the user's zones. Runs
    of users who see everything (and runs from before scopes) are not."""
    return row.area is not None and set(row.area) <= zones


def _view(row: DiagnosisRunRow) -> RunView:
    return RunView(
        id=row.id,
        target_kind=row.target_kind,
        target_id=row.target_id,
        target_name=row.target_name,
        state=row.state,
        verdict=row.verdict,
        failure=row.failure,
        requested_by=row.requested_by,
        created_at=row.created_at,
        started_at=row.started_at,
        finished_at=row.finished_at,
        tool_calls=row.tool_calls,
        simulated=row.simulated,
        assistant=_assistant(row),
    )


class DiagnosisService:
    def __init__(
        self,
        factory: SessionFactory,
        clock: Clock,
        registry: ToolRegistry,
        *,
        max_tool_calls: int = budget.MAX_TOOL_CALLS,
        max_seconds: float = budget.MAX_RUN_SECONDS,
        concurrency: int = 2,
        assistant: LLMProvider | None = None,
        assistant_turns: int = 8,
        assistant_seconds: float = 180,
    ) -> None:
        self._factory = factory
        self._clock = clock
        self._registry = registry
        self._max_calls = int(budget.capped(max_tool_calls, budget.MAX_TOOL_CALLS))
        self._max_seconds = budget.capped(max_seconds, budget.MAX_RUN_SECONDS)
        self._slots = asyncio.Semaphore(concurrency)
        self._tasks: dict[uuid.UUID, asyncio.Task[None]] = {}
        self._cancel: set[uuid.UUID] = set()
        self._reserved = 0
        self._assistant = assistant
        self._assistant_turns = assistant_turns
        self._assistant_seconds = assistant_seconds

    @property
    def assistant(self) -> LLMProvider | None:
        return self._assistant

    def set_assistant(self, assistant: LLMProvider | None) -> None:
        """Use another provider for new runs; running ones keep theirs."""
        self._assistant = assistant

    def recover(self) -> int:
        """Runs left active by a previous process can never finish: mark them failed."""
        with transaction(self._factory) as session:
            rows = list(
                session.scalars(select(DiagnosisRunRow).where(DiagnosisRunRow.state.in_(ACTIVE)))
            )
            for row in rows:
                row.state = RunState.FAILED
                row.failure = "interrupted"
                row.finished_at = self._clock.now()
            return len(rows)

    async def start(
        self,
        kind: TargetKind,
        target_id: uuid.UUID,
        actor: str,
        *,
        use_assistant: bool = True,
        visible: frozenset[uuid.UUID] | None = None,
        area: frozenset[str] | None = None,
    ) -> RunView | None:
        """``visible``: the resources the user sees, ``area``: its zones (ADR 0020); the
        run examines and names only those, and a target outside them does not exist."""
        # Check and reserve without awaiting in between, so concurrent requests cannot
        # all pass the check.
        if len(self._tasks) + self._reserved >= MAX_ACTIVE_RUNS:
            raise TooManyRunsError
        self._reserved += 1
        try:
            assistant = self._assistant if use_assistant else None
            created = await asyncio.to_thread(
                self._create, kind, target_id, actor, assistant, visible, area
            )
        finally:
            self._reserved -= 1
        if created is None:
            return None
        view, target = created
        task = asyncio.create_task(self._execute(view.id, target, actor, assistant, visible))
        self._tasks[view.id] = task
        task.add_done_callback(lambda _: self._tasks.pop(view.id, None))
        return view

    def _create(
        self,
        kind: TargetKind,
        target_id: uuid.UUID,
        actor: str,
        assistant: LLMProvider | None,
        visible: frozenset[uuid.UUID] | None = None,
        area: frozenset[str] | None = None,
    ) -> tuple[RunView, Target] | None:
        with transaction(self._factory) as session:
            target = resolve_target(session, kind, target_id, visible)
            if target is None:
                return None
            if visible is not None:
                if kind is TargetKind.RESOURCE and target_id not in visible:
                    return None
                if kind is TargetKind.INCIDENT:
                    title = titles_for(session, {target_id}, set(visible))[target_id]
                    if title is None:
                        return None
                    # The title may name an origin outside the user's area.
                    target = replace(target, name=title)
            now = self._clock.now()
            row = DiagnosisRunRow(
                target_kind=kind,
                target_id=target_id,
                target_name=target.name[:255],
                state=RunState.QUEUED,
                requested_by=actor,
                created_at=now,
                area=None if area is None else sorted(area),
                assistant=(
                    f"{assistant.disclosure.provider}:{assistant.disclosure.model}"[:200]
                    if assistant
                    else None
                ),
            )
            session.add(row)
            session.flush()
            record(
                session,
                at=now,
                actor=actor,
                action=AuditAction.DIAGNOSIS_STARTED,
                outcome=AuditOutcome.SUCCESS,
                detail=f"{kind.value} {target.name}"[:1000],
                run_id=row.id,
            )
            return _view(row), target

    async def cancel(self, run_id: uuid.UUID, actor: str) -> RunView | None:
        view = await asyncio.to_thread(self._request_cancel, run_id, actor)
        task = self._tasks.get(run_id)
        if view is not None and view.state is RunState.QUEUED and task is not None:
            task.cancel()  # still waiting for a slot: nothing to finish cleanly
        return view

    def _request_cancel(self, run_id: uuid.UUID, actor: str) -> RunView | None:
        with transaction(self._factory) as session:
            row = session.get(DiagnosisRunRow, run_id)
            if row is None:
                return None
            if row.state in ACTIVE:
                self._cancel.add(run_id)
                record(
                    session,
                    at=self._clock.now(),
                    actor=actor,
                    action=AuditAction.DIAGNOSIS_CANCELLED,
                    outcome=AuditOutcome.SUCCESS,
                    run_id=run_id,
                )
            return _view(row)

    async def wait(self, run_id: uuid.UUID) -> None:
        task = self._tasks.get(run_id)
        if task is not None:
            await asyncio.shield(task)

    async def shutdown(self) -> None:
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def _set(self, run_id: uuid.UUID, **fields: object) -> None:
        with transaction(self._factory) as session:
            row = session.get(DiagnosisRunRow, run_id)
            if row is not None:
                for key, value in fields.items():
                    setattr(row, key, value)

    async def _execute(
        self,
        run_id: uuid.UUID,
        target: Target,
        actor: str,
        assistant: LLMProvider | None,
        visible: frozenset[uuid.UUID] | None = None,
    ) -> None:
        state: RunState = RunState.FAILED
        failure: str | None = "internal_error"
        report: Report | None = None
        assisted: AssistOutcome | None = None
        inv: Investigation | None = None
        scope: RunScope | None = None
        try:
            async with self._slots:
                if run_id in self._cancel:
                    raise Cancelled
                scope_ids = await asyncio.to_thread(self._scope, target)
                if visible is not None:
                    scope_ids = scope_ids & visible
                await asyncio.to_thread(
                    self._set, run_id, state=RunState.RUNNING, started_at=self._clock.now()
                )
                scope = RunScope(
                    run_id=run_id,
                    actor=actor,
                    resource_ids=scope_ids,
                    visible=visible,
                    max_calls=self._max_calls,
                    deadline=time.monotonic()
                    + self._max_seconds
                    + (self._assistant_seconds if assistant else 0),
                )
                inv = Investigation(self._registry, scope, cancelled=lambda: run_id in self._cancel)
                draft = await investigate(inv, self._factory, target)
                if assistant is not None:
                    rows = await asyncio.to_thread(self._resources)
                    assisted = await assist(
                        assistant,
                        inv,
                        target,
                        draft,
                        rows,
                        max_turns=self._assistant_turns,
                        max_seconds=self._assistant_seconds,
                    )
                    if assisted.report is not None:
                        draft = assisted.report
                    else:
                        note = (
                            f"The AI assistant did not finish ({assisted.failure}); "
                            "this is the rule-based report."
                        )
                        draft = draft.model_copy(
                            update={"uncertainties": [note, *draft.uncertainties]}
                        )
                if run_id in self._cancel:
                    raise Cancelled
                evidence = {
                    c.evidence.id: c.evidence.resource_id for c, _ in inv.calls if c.evidence
                }
                report = check_top_cause(validate_report(draft, evidence), inv)
                state, failure = RunState.SUCCEEDED, None
        except Cancelled:
            state, failure = RunState.CANCELLED, None
        except asyncio.CancelledError:
            if run_id not in self._cancel:
                state, failure = RunState.FAILED, "interrupted"  # shutting down
                raise
            state, failure = RunState.CANCELLED, None
        except Exception:
            log.exception("diagnosis run %s failed", run_id)
        finally:
            self._cancel.discard(run_id)
            simulated = inv is not None and any(
                c.evidence is not None and mentions_simulated(c.evidence.content)
                for c, _ in inv.calls
            )
            try:
                # Shielded: the end state is written even while the task is cancelled.
                await asyncio.shield(
                    asyncio.to_thread(
                        self._finish,
                        run_id,
                        state,
                        failure,
                        report,
                        scope.calls if scope else 0,
                        simulated,
                        assisted,
                    )
                )
            except Exception:
                log.exception("could not record the end of diagnosis run %s", run_id)

    def _finish(
        self,
        run_id: uuid.UUID,
        state: RunState,
        failure: str | None,
        report: Report | None,
        tool_calls: int,
        simulated: bool,
        assisted: AssistOutcome | None,
    ) -> None:
        with transaction(self._factory) as session:
            row = session.get(DiagnosisRunRow, run_id)
            if row is None:
                return
            row.state = state
            row.failure = failure
            row.finished_at = self._clock.now()
            row.tool_calls = tool_calls
            row.simulated = simulated
            if assisted is not None:
                row.assistant_model = assisted.model[:200] or None
                row.assistant_failure = assisted.failure
                row.assistant_turns = assisted.turns
                row.assistant_input_tokens = assisted.usage.input_tokens
                row.assistant_output_tokens = assisted.usage.output_tokens
            elif row.assistant is not None and state is not RunState.SUCCEEDED:
                row.assistant_failure = "not_reached"
            if report is not None:
                row.report = report.model_dump(mode="json")
                row.verdict = report.verdict
            record(
                session,
                at=self._clock.now(),
                actor="system",
                action=AuditAction.DIAGNOSIS_FINISHED,
                outcome=AuditOutcome.SUCCESS
                if state is RunState.SUCCEEDED
                else AuditOutcome.FAILED,
                detail=state.value + (f", verdict {report.verdict.value}" if report else ""),
                run_id=run_id,
            )

    def _resources(self) -> dict[uuid.UUID, ResourceRow]:
        with self._factory() as session:
            rows = list(session.scalars(select(ResourceRow)))
            for row in rows:
                session.expunge(row)
            return {r.id: r for r in rows}

    def _scope(self, target: Target) -> frozenset[uuid.UUID]:
        with self._factory() as session:
            return build_scope(session, target)

    # --- Reads ---

    def list(
        self,
        target_id: uuid.UUID | None = None,
        limit: int = 20,
        zones: frozenset[str] | None = None,
    ) -> list[RunView]:
        with self._factory() as session:
            query = select(DiagnosisRunRow).order_by(DiagnosisRunRow.id.desc())
            if target_id is not None:
                query = query.where(DiagnosisRunRow.target_id == target_id)
            if zones is None:
                return [_view(r) for r in session.scalars(query.limit(limit))]
            shown = (r for r in session.scalars(query.limit(500)) if _shown(r, zones))
            return [_view(r) for r, _ in zip(shown, range(limit), strict=False)]

    def get(self, run_id: uuid.UUID, zones: frozenset[str] | None = None) -> RunDetailView | None:
        with self._factory() as session:
            row = session.get(DiagnosisRunRow, run_id)
            if row is None or (zones is not None and not _shown(row, zones)):
                return None
            evidence: Sequence[EvidenceRow] = list(
                session.scalars(
                    select(EvidenceRow).where(EvidenceRow.run_id == run_id).order_by(EvidenceRow.id)
                )
            )
            calls = list(
                session.scalars(
                    select(ToolCallRow).where(ToolCallRow.run_id == run_id).order_by(ToolCallRow.id)
                )
            )
            names = {
                r.id: r.name
                for r in session.scalars(
                    select(ResourceRow).where(ResourceRow.id.in_({e.resource_id for e in evidence}))
                )
            }
            return RunDetailView(
                **_view(row).model_dump(),
                report=Report.model_validate(row.report) if row.report else None,
                evidence=[
                    EvidenceView(
                        id=e.id,
                        tool=e.tool,
                        resource_id=e.resource_id,
                        resource_name=names.get(e.resource_id),
                        source=e.source,
                        observed_at=e.observed_at,
                        collected_at=e.collected_at,
                        content=e.content,
                        content_sha256=e.content_sha256,
                        truncated=e.truncated,
                        redactions=e.redactions,
                    )
                    for e in evidence
                ],
                calls=[
                    ToolCallView(
                        id=c.id,
                        tool=c.tool,
                        arguments=c.arguments,
                        outcome=c.outcome,
                        error=c.error,
                        started_at=c.started_at,
                        duration_ms=c.duration_ms,
                        evidence_id=c.evidence_id,
                    )
                    for c in calls
                ],
            )
