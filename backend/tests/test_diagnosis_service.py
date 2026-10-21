"""Run lifecycle under concurrency: queueing, limits, cancellation, shutdown."""

import asyncio
import uuid
from typing import ClassVar

import pytest
from sqlalchemy import select

from nexus3d.audit.models import AuditEventRow
from nexus3d.connectors.mock import MockConnector, load_scenario
from nexus3d.db import SessionFactory
from nexus3d.diagnosis.service import DiagnosisService, TooManyRunsError
from nexus3d.diagnosis.views import RunView
from nexus3d.domain import AuditAction, RunState, TargetKind
from nexus3d.domain.clock import FixedClock
from nexus3d.incidents.broadcast import Broadcaster
from nexus3d.inventory.models import ResourceRow
from nexus3d.sources import ConfiguredSource, ConnectorGateway, Runtime
from nexus3d.tools.builtin import DependenciesArgs
from nexus3d.tools.models import ToolCallRow
from nexus3d.tools.registry import Tool, ToolArgs, ToolEnv, ToolOutput, ToolRegistry


class _Gate:
    """Holds every run inside its first tool call until released."""

    def __init__(self) -> None:
        self.open = asyncio.Event()
        self.entered = asyncio.Event()


def _gated_tool(gate: _Gate) -> Tool:
    class Blocking(Tool):
        name: ClassVar[str] = "list_dependencies"
        description: ClassVar[str] = "test: waits for the gate"
        Args: ClassVar[type[ToolArgs]] = DependenciesArgs

        async def run(self, args: ToolArgs, env: ToolEnv) -> ToolOutput:
            gate.entered.set()
            await gate.open.wait()
            return ToolOutput(
                content={"resource": "x", "depends_on": [], "depended_on_by": []},
                resource_id=args.resource_id,
                source="demo",
                observed_at=None,
            )

    return Blocking()


@pytest.fixture
def factory(session_factory: SessionFactory, clock: FixedClock) -> SessionFactory:
    sources = [ConfiguredSource("demo", MockConnector(load_scenario("demo"), clock))]
    asyncio.run(Runtime(sources, session_factory, clock, Broadcaster()).refresh())
    return session_factory


def _service(factory: SessionFactory, clock: FixedClock, gate: _Gate) -> DiagnosisService:
    registry = ToolRegistry(ToolEnv(factory, ConnectorGateway(list), clock))
    registry.register(_gated_tool(gate))
    return DiagnosisService(factory, clock, registry, concurrency=1)


def _postgres(factory: SessionFactory) -> uuid.UUID:
    with factory() as session:
        row = session.scalar(select(ResourceRow).where(ResourceRow.external_id == "postgres"))
        assert row is not None
        return row.id


def _state(service: DiagnosisService, run_id: uuid.UUID) -> RunState:
    run = service.get(run_id)
    assert run is not None
    return run.state


def test_concurrent_starts_cannot_exceed_the_limit(
    factory: SessionFactory, clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("nexus3d.diagnosis.service.MAX_ACTIVE_RUNS", 2)
    target = _postgres(factory)

    async def scenario() -> list[RunView | BaseException | None]:
        gate = _Gate()
        service = _service(factory, clock, gate)
        results = await asyncio.gather(
            *(service.start(TargetKind.RESOURCE, target, "admin") for _ in range(8)),
            return_exceptions=True,
        )
        gate.open.set()
        await service.shutdown()
        return results

    results = asyncio.run(scenario())

    assert sum(isinstance(r, TooManyRunsError) for r in results) == 6


def test_a_queued_run_is_cancelled_at_once(factory: SessionFactory, clock: FixedClock) -> None:
    target = _postgres(factory)

    async def scenario() -> tuple[RunState, RunState]:
        gate = _Gate()
        service = _service(factory, clock, gate)
        first = await service.start(TargetKind.RESOURCE, target, "admin")
        second = await service.start(TargetKind.RESOURCE, target, "admin")
        assert first is not None and second is not None
        await gate.entered.wait()  # the first run holds the only slot

        await service.cancel(second.id, "admin")
        await service.wait(second.id)
        queued_state = _state(service, second.id)

        gate.open.set()
        await service.wait(first.id)
        await service.shutdown()
        return queued_state, _state(service, first.id)

    queued, running = asyncio.run(scenario())

    assert queued is RunState.CANCELLED
    assert running is RunState.SUCCEEDED


def test_a_running_run_stops_at_its_next_check(factory: SessionFactory, clock: FixedClock) -> None:
    target = _postgres(factory)

    async def scenario() -> uuid.UUID:
        gate = _Gate()
        service = _service(factory, clock, gate)
        run = await service.start(TargetKind.RESOURCE, target, "admin")
        assert run is not None
        await gate.entered.wait()
        await service.cancel(run.id, "admin")
        gate.open.set()
        await service.wait(run.id)
        await service.shutdown()
        return run.id

    run_id = asyncio.run(scenario())

    with factory() as session:
        calls = list(session.scalars(select(ToolCallRow).where(ToolCallRow.run_id == run_id)))
    assert len(calls) == 1  # the call in flight finished; no further checks were made
    service = _service(factory, clock, _Gate())
    assert _state(service, run_id) is RunState.CANCELLED


def test_shutdown_records_the_interrupted_tool_call_and_run(
    factory: SessionFactory, clock: FixedClock
) -> None:
    target = _postgres(factory)

    async def scenario() -> uuid.UUID:
        gate = _Gate()
        service = _service(factory, clock, gate)
        run = await service.start(TargetKind.RESOURCE, target, "admin")
        assert run is not None
        await gate.entered.wait()
        await service.shutdown()
        return run.id

    run_id = asyncio.run(scenario())

    with factory() as session:
        [call] = session.scalars(select(ToolCallRow).where(ToolCallRow.run_id == run_id))
        audit = list(
            session.scalars(
                select(AuditEventRow).where(
                    AuditEventRow.run_id == run_id, AuditEventRow.action == AuditAction.TOOL_CALL
                )
            )
        )
    assert call.error == "cancelled"
    assert len(audit) == 1
    service = _service(factory, clock, _Gate())
    run = service.get(run_id)
    assert run is not None
    assert run.state is RunState.FAILED
    assert run.failure == "interrupted"
