"""Diagnosis run lifecycle: queued -> running -> succeeded | failed | cancelled."""

import asyncio
import logging
import time
import uuid
from collections.abc import Sequence

from sqlalchemy import select

from nexus3d.audit.log import record
from nexus3d.db import SessionFactory, transaction
from nexus3d.diagnosis.models import DiagnosisRunRow
from nexus3d.diagnosis.report import Report, validate_report
from nexus3d.diagnosis.views import EvidenceView, RunDetailView, RunView, ToolCallView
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
from nexus3d.inventory.models import ResourceRow
from nexus3d.tools import budget
from nexus3d.tools.models import EvidenceRow, ToolCallRow
from nexus3d.tools.registry import RunScope, ToolRegistry

log = logging.getLogger(__name__)

ACTIVE = (RunState.QUEUED, RunState.RUNNING)
MAX_ACTIVE_RUNS = 10
"""Queued plus running; further requests are refused until one finishes."""


class TooManyRunsError(Exception):
    pass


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

    async def start(self, kind: TargetKind, target_id: uuid.UUID, actor: str) -> RunView | None:
        # Check and reserve without awaiting in between, so concurrent requests cannot
        # all pass the check.
        if len(self._tasks) + self._reserved >= MAX_ACTIVE_RUNS:
            raise TooManyRunsError
        self._reserved += 1
        try:
            created = await asyncio.to_thread(self._create, kind, target_id, actor)
        finally:
            self._reserved -= 1
        if created is None:
            return None
        view, target = created
        task = asyncio.create_task(self._execute(view.id, target, actor))
        self._tasks[view.id] = task
        task.add_done_callback(lambda _: self._tasks.pop(view.id, None))
        return view

    def _create(
        self, kind: TargetKind, target_id: uuid.UUID, actor: str
    ) -> tuple[RunView, Target] | None:
        with transaction(self._factory) as session:
            target = resolve_target(session, kind, target_id)
            if target is None:
                return None
            now = self._clock.now()
            row = DiagnosisRunRow(
                target_kind=kind,
                target_id=target_id,
                target_name=target.name[:255],
                state=RunState.QUEUED,
                requested_by=actor,
                created_at=now,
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

    async def _execute(self, run_id: uuid.UUID, target: Target, actor: str) -> None:
        state: RunState = RunState.FAILED
        failure: str | None = "internal_error"
        report: Report | None = None
        inv: Investigation | None = None
        scope: RunScope | None = None
        try:
            async with self._slots:
                if run_id in self._cancel:
                    raise Cancelled
                scope_ids = await asyncio.to_thread(self._scope, target)
                await asyncio.to_thread(
                    self._set, run_id, state=RunState.RUNNING, started_at=self._clock.now()
                )
                scope = RunScope(
                    run_id=run_id,
                    actor=actor,
                    resource_ids=scope_ids,
                    max_calls=self._max_calls,
                    deadline=time.monotonic() + self._max_seconds,
                )
                inv = Investigation(self._registry, scope, cancelled=lambda: run_id in self._cancel)
                draft = await investigate(inv, self._factory, target)
                if run_id in self._cancel:
                    raise Cancelled
                evidence_ids = {c.evidence.id for c, _ in inv.calls if c.evidence}
                report = validate_report(draft, evidence_ids)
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

    def _scope(self, target: Target) -> frozenset[uuid.UUID]:
        with self._factory() as session:
            return build_scope(session, target)

    # --- Reads ---

    def list(self, target_id: uuid.UUID | None = None, limit: int = 20) -> list[RunView]:
        with self._factory() as session:
            query = select(DiagnosisRunRow).order_by(DiagnosisRunRow.id.desc()).limit(limit)
            if target_id is not None:
                query = query.where(DiagnosisRunRow.target_id == target_id)
            return [_view(r) for r in session.scalars(query)]

    def get(self, run_id: uuid.UUID) -> RunDetailView | None:
        with self._factory() as session:
            row = session.get(DiagnosisRunRow, run_id)
            if row is None:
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
