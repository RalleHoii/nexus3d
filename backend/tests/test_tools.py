import asyncio
import typing
import uuid
from collections.abc import Iterator
from datetime import timedelta
from typing import Annotated, Any, ClassVar

import pytest
from pydantic import Field
from sqlalchemy import func, select

from nexus3d.audit.models import AuditEventRow
from nexus3d.connectors.mock import MockConnector, load_scenario
from nexus3d.db import SessionFactory
from nexus3d.domain import AuditAction, ToolOutcome
from nexus3d.domain.clock import FixedClock
from nexus3d.incidents.broadcast import Broadcaster
from nexus3d.inventory.models import ResourceRow
from nexus3d.sources import ConfiguredSource, ConnectorGateway, Runtime
from nexus3d.tools import budget
from nexus3d.tools.builtin import BUILTIN_TOOLS
from nexus3d.tools.models import EvidenceRow, ToolCallRow
from nexus3d.tools.redaction import REDACTED, redact_text
from nexus3d.tools.registry import (
    RunScope,
    Tool,
    ToolArgs,
    ToolEnv,
    ToolOutput,
    ToolRegistrationError,
    ToolRegistry,
    _truncate,
)


@pytest.fixture
def mock(clock: FixedClock) -> MockConnector:
    return MockConnector(load_scenario("demo"), clock)


@pytest.fixture
def registry(
    session_factory: SessionFactory, clock: FixedClock, mock: MockConnector
) -> Iterator[ToolRegistry]:
    sources = [ConfiguredSource("demo", mock)]
    asyncio.run(Runtime(sources, session_factory, clock, Broadcaster()).refresh())
    reg = ToolRegistry(ToolEnv(session_factory, ConnectorGateway(sources), clock))
    for tool in BUILTIN_TOOLS:
        reg.register(tool)
    yield reg


def _ids(factory: SessionFactory) -> dict[str, uuid.UUID]:
    with factory() as session:
        return {r.external_id: r.id for r in session.scalars(select(ResourceRow))}


def _scope(ids: dict[str, uuid.UUID], *names: str, max_calls: int = 20) -> RunScope:
    return RunScope(
        run_id=uuid.uuid4(),
        actor="tester",
        resource_ids=frozenset(ids[n] for n in names),
        max_calls=max_calls,
    )


def _call(reg: ToolRegistry, scope: RunScope, tool: str, **args: Any) -> Any:
    return asyncio.run(reg.call(scope, tool, args))


# --- Registry introspection: the read-only and argument rules hold for every tool ---


def test_every_registered_tool_is_read_only_with_safe_arguments(registry: ToolRegistry) -> None:
    assert set(registry.tools) == {
        "check_status",
        "list_dependencies",
        "recent_changes",
        "read_logs",
    }
    for tool in registry.tools.values():
        assert tool.read_only is True
        for name, info in tool.Args.model_fields.items():
            assert info.annotation is not str, f"{tool.name}.{name} takes free text"
            assert info.annotation in (uuid.UUID, int, bool), f"{tool.name}.{name}"


class _TextArgs(ToolArgs):
    url: str


class _UnboundedArgs(ToolArgs):
    count: int


class _BoundedArgs(ToolArgs):
    count: Annotated[int, Field(ge=1, le=5)] = 1


def _tool(args: type[ToolArgs], *, read_only: bool = True) -> Tool:
    class Custom(Tool):
        name: ClassVar[str] = "custom"
        description: ClassVar[str] = "test"
        Args: ClassVar[type[ToolArgs]] = args

        async def run(self, a: ToolArgs, env: ToolEnv) -> ToolOutput:
            raise NotImplementedError

    Custom.read_only = read_only
    return Custom()


@pytest.mark.parametrize(
    ("args", "read_only", "message"),
    [
        (_TextArgs, True, "not allowed"),
        (_UnboundedArgs, True, "bounds"),
        (_BoundedArgs, False, "read-only"),
    ],
)
def test_unsafe_tools_cannot_be_registered(
    registry: ToolRegistry, args: type[ToolArgs], read_only: bool, message: str
) -> None:
    with pytest.raises(ToolRegistrationError, match=message):
        registry.register(_tool(args, read_only=read_only))


def test_bounded_tool_can_be_registered(registry: ToolRegistry) -> None:
    registry.register(_tool(_BoundedArgs))
    assert "custom" in registry.tools


# --- Calls: validation, scope, budget, audit ---


def test_check_status_produces_evidence(
    registry: ToolRegistry, session_factory: SessionFactory
) -> None:
    ids = _ids(session_factory)
    result = _call(
        registry, _scope(ids, "postgres"), "check_status", resource_id=str(ids["postgres"])
    )

    assert result.outcome == ToolOutcome.SUCCESS
    evidence = result.evidence
    assert evidence.content["live"] is True
    assert {s["signal"] for s in evidence.content["signals"]} == {"availability", "connections"}
    assert len(evidence.content_sha256) == 64


@pytest.mark.parametrize(
    "args",
    [
        {"resource_id": "https://example.test/admin"},
        {"resource_id": "; rm -rf /"},
        {"resource_id": None},
        {},
    ],
)
def test_arguments_that_are_not_resource_ids_are_refused(
    registry: ToolRegistry, session_factory: SessionFactory, args: dict[str, Any]
) -> None:
    ids = _ids(session_factory)

    result = asyncio.run(registry.call(_scope(ids, "postgres"), "check_status", args))

    assert result.outcome == ToolOutcome.DENIED
    assert str(result.error).startswith("invalid_arguments")
    assert result.evidence is None


def test_extra_arguments_are_refused(
    registry: ToolRegistry, session_factory: SessionFactory
) -> None:
    ids = _ids(session_factory)
    result = _call(
        registry,
        _scope(ids, "postgres"),
        "read_logs",
        resource_id=str(ids["postgres"]),
        path="/etc/passwd",
    )

    assert result.outcome == ToolOutcome.DENIED
    assert result.error == "invalid_arguments: path"


def test_out_of_bounds_parameters_are_refused(
    registry: ToolRegistry, session_factory: SessionFactory
) -> None:
    ids = _ids(session_factory)
    result = _call(
        registry,
        _scope(ids, "postgres"),
        "read_logs",
        resource_id=str(ids["postgres"]),
        limit=10_000,
    )

    assert result.outcome == ToolOutcome.DENIED


def test_resources_outside_the_scope_are_refused(
    registry: ToolRegistry, session_factory: SessionFactory
) -> None:
    ids = _ids(session_factory)
    result = _call(registry, _scope(ids, "postgres"), "check_status", resource_id=str(ids["redis"]))

    assert result.outcome == ToolOutcome.DENIED
    assert result.error == "out_of_scope"


def test_unknown_tools_are_refused(registry: ToolRegistry, session_factory: SessionFactory) -> None:
    ids = _ids(session_factory)
    result = _call(
        registry, _scope(ids, "postgres"), "restart_service", resource_id=str(ids["postgres"])
    )

    assert result.outcome == ToolOutcome.DENIED
    assert result.error == "unknown_tool"


def test_budget_is_enforced(registry: ToolRegistry, session_factory: SessionFactory) -> None:
    ids = _ids(session_factory)
    scope = _scope(ids, "postgres", max_calls=3)

    outcomes = [
        _call(registry, scope, "check_status", resource_id=str(ids["postgres"])).outcome
        for _ in range(5)
    ]

    assert outcomes == [ToolOutcome.SUCCESS] * 3 + [ToolOutcome.DENIED] * 2


def test_configured_budget_cannot_exceed_the_hard_limit(session_factory: SessionFactory) -> None:
    scope = RunScope(run_id=uuid.uuid4(), actor="t", resource_ids=frozenset(), max_calls=10_000)

    assert scope.max_calls == budget.MAX_TOOL_CALLS


def test_every_attempt_writes_exactly_one_audit_entry(
    registry: ToolRegistry, session_factory: SessionFactory
) -> None:
    ids = _ids(session_factory)
    scope = _scope(ids, "postgres", max_calls=4)
    attempts: list[tuple[str, dict[str, Any]]] = [
        ("check_status", {"resource_id": str(ids["postgres"])}),
        ("check_status", {"resource_id": "not-an-id"}),
        ("check_status", {"resource_id": str(ids["redis"])}),
        ("delete_everything", {}),
        ("read_logs", {"resource_id": str(ids["postgres"])}),  # over budget
    ]
    for tool, args in attempts:
        asyncio.run(registry.call(scope, tool, args))

    with session_factory() as session:
        audit = session.scalar(
            select(func.count())
            .select_from(AuditEventRow)
            .where(
                AuditEventRow.run_id == scope.run_id, AuditEventRow.action == AuditAction.TOOL_CALL
            )
        )
        calls = session.scalar(
            select(func.count()).select_from(ToolCallRow).where(ToolCallRow.run_id == scope.run_id)
        )
    assert audit == calls == len(attempts)


def test_unsupported_capability_fails_cleanly(
    session_factory: SessionFactory, clock: FixedClock, registry: ToolRegistry
) -> None:
    class NoLogs(ConnectorGateway):
        def capabilities(self, source_name: str) -> frozenset[typing.Any]:
            return super().capabilities(source_name) - {"query_logs"}

    gateway = NoLogs([])
    gateway._connectors = registry._env.gateway._connectors  # type: ignore[attr-defined]
    reg = ToolRegistry(ToolEnv(session_factory, gateway, clock))
    for tool in BUILTIN_TOOLS:
        reg.register(tool)
    ids = _ids(session_factory)

    result = _call(reg, _scope(ids, "postgres"), "read_logs", resource_id=str(ids["postgres"]))

    assert result.outcome == ToolOutcome.FAILED
    assert result.error.startswith("unsupported")


# --- Results: logs, redaction, truncation, immutability of evidence ---


def test_logs_are_read_from_the_source(
    registry: ToolRegistry, session_factory: SessionFactory, mock: MockConnector
) -> None:
    mock.activate("database-outage")
    ids = _ids(session_factory)

    result = _call(registry, _scope(ids, "postgres"), "read_logs", resource_id=str(ids["postgres"]))

    messages = [line["message"] for line in result.evidence.content["lines"]]
    assert any("PANIC" in m for m in messages)
    assert all(
        line["simulated"] for line in result.evidence.content["lines"] if "PANIC" in line["message"]
    )


def test_secrets_in_logs_are_redacted_before_storage(
    registry: ToolRegistry, session_factory: SessionFactory, mock: MockConnector, clock: FixedClock
) -> None:
    from nexus3d.connectors.mock.scenario import ScenarioLog

    pg = next(r for r in mock._scenario.resources if r.id == "postgres")
    object.__setattr__(
        pg,
        "logs",
        [
            ScenarioLog(
                level="error",
                message="connect postgres://app:hunter2@db.test/shop failed; password=hunter2",
            )
        ],
    )
    ids = _ids(session_factory)

    result = _call(registry, _scope(ids, "postgres"), "read_logs", resource_id=str(ids["postgres"]))

    assert result.evidence.redactions == 2
    with session_factory() as session:
        stored = session.get(EvidenceRow, result.evidence.id)
        assert stored is not None
        assert "hunter2" not in str(stored.content)


def test_large_results_are_truncated(
    registry: ToolRegistry, session_factory: SessionFactory, mock: MockConnector
) -> None:
    from nexus3d.connectors.mock.scenario import ScenarioLog

    pg = next(r for r in mock._scenario.resources if r.id == "postgres")
    object.__setattr__(pg, "logs", [ScenarioLog(level="info", message="x" * 400)] * 200)
    ids = _ids(session_factory)

    result = _call(
        registry, _scope(ids, "postgres"), "read_logs", resource_id=str(ids["postgres"]), limit=200
    )

    assert result.evidence.truncated is True
    assert result.evidence.content["truncated"] is True
    assert 0 < len(result.evidence.content["lines"]) < 200


def test_truncation_keeps_the_newest_log_lines() -> None:
    lines = [{"n": i, "message": "x" * 100} for i in range(100)]
    deps = [{"n": i, "name": "y" * 100} for i in range(100)]

    content, truncated = _truncate({"lines": lines, "depends_on": deps}, 8 * 1024)

    assert truncated
    assert content["lines"][-1]["n"] == 99  # newest last, kept
    assert content["lines"][0]["n"] > 0
    assert content["depends_on"][0]["n"] == 0  # nearest first, kept


def test_dependencies_and_changes(
    registry: ToolRegistry, session_factory: SessionFactory, mock: MockConnector, clock: FixedClock
) -> None:
    ids = _ids(session_factory)
    deps = _call(
        registry,
        _scope(ids, "site-cloud"),
        "list_dependencies",
        resource_id=str(ids["site-cloud"]),
        depth=3,
    )
    names = {d["name"] for d in deps.evidence.content["depends_on"]}
    assert {"caddy", "nextcloud", "postgres"} <= names

    changes = _call(
        registry, _scope(ids, "postgres"), "recent_changes", resource_id=str(ids["postgres"])
    )
    assert changes.evidence.content["changes"] == []


# --- Redaction patterns ---

# Fake credentials, assembled at runtime so the secret scanner does not flag the source.
_FAKE_AWS_KEY = "AKIA" + "ABCDEFGHIJKLMNOP"
_FAKE_JWT = ".".join(["eyJhbGciOiJIUzI1NiJ9", "eyJzdWIiOiIxMjM0NTY3ODkwIn0", "abcdefghijklmn"])
_FAKE_API_KEY = "abcd" + "1234efgh"


@pytest.mark.parametrize(
    ("text", "leak"),
    [
        ("password=hunter2", "hunter2"),
        (f'api_key: "{_FAKE_API_KEY}"', _FAKE_API_KEY),
        ("Authorization: Bearer abcdefghijklmnop", "abcdefghijklmnop"),
        ("https://user:s3cret@db.example/x", "s3cret"),
        (f"{_FAKE_AWS_KEY} leaked", _FAKE_AWS_KEY),
        ("-----BEGIN RSA PRIVATE KEY-----\nMIIE\n-----END RSA PRIVATE KEY-----", "MIIE"),
        (f"token {_FAKE_JWT}", "eyJhbGci"),
        ("DB_PASSWORD=hunter2hunter2", "hunter2hunter2"),
        ("access_token=" + _FAKE_API_KEY, _FAKE_API_KEY),
        ("refresh_token: abc", "abc"),
        ('{"password": "hunter2"}', "hunter2"),
        ("{'client_secret': 'xyz789xyz'}", "xyz789xyz"),
        ("X-Api-Key: k3yk3yk3y", "k3yk3yk3y"),
        ("POSTGRES_PASSWORD='s p a c e'", "s p a c e"),
    ],
)
def test_redaction(text: str, leak: str) -> None:
    clean, count = redact_text(text)

    assert leak not in clean
    assert REDACTED in clean
    assert count >= 1


def test_redaction_leaves_ordinary_text_alone() -> None:
    text = "GET /api/orders 503 5002ms (postgres:5432 connection refused)"

    assert redact_text(text) == (text, 0)


def test_evidence_observed_at_comes_from_the_source(
    registry: ToolRegistry, session_factory: SessionFactory, clock: FixedClock
) -> None:
    ids = _ids(session_factory)
    clock.set(clock.now() + timedelta(seconds=30))

    result = _call(
        registry, _scope(ids, "grafana"), "check_status", resource_id=str(ids["grafana"])
    )

    # grafana's last report is 15 minutes old: served as unknown, observed long before collection.
    assert result.evidence.content["signals"][0]["status"] == "unknown"
    assert result.evidence.observed_at < result.evidence.collected_at - timedelta(minutes=10)
