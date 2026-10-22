"""Allowlist of read-only diagnosis tools and the single entry point to call them.

Every attempted call goes through ``ToolRegistry.call``, which validates and
scopes the arguments, enforces the run's budget, runs the tool with a time
limit, redacts and truncates the result, stores it as immutable evidence and
writes exactly one audit entry (ADR 0004).
"""

import asyncio
import enum
import hashlib
import json
import logging
import time
import types
import typing
import uuid
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, ClassVar

from annotated_types import Ge, Le
from pydantic import BaseModel, ConfigDict, ValidationError

from nexus3d.audit.log import record
from nexus3d.db import SessionFactory, transaction
from nexus3d.domain import AuditAction, AuditOutcome, ToolOutcome
from nexus3d.domain.clock import Clock
from nexus3d.tools import budget
from nexus3d.tools.gateway import SourceGateway
from nexus3d.tools.models import EvidenceRow, ToolCallRow
from nexus3d.tools.redaction import redact

log = logging.getLogger(__name__)


class ToolArgs(BaseModel):
    """Base for tool arguments: a resource id plus bounded parameters, nothing else."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    resource_id: uuid.UUID


@dataclass(frozen=True, slots=True)
class ToolOutput:
    content: dict[str, Any]
    resource_id: uuid.UUID
    source: str
    observed_at: datetime | None


class ToolUnsupportedError(Exception):
    """The resource's source does not offer the data this tool needs."""


@dataclass(slots=True)
class ToolEnv:
    """What a tool may use: stored inventory (read) and the read-only gateway."""

    factory: SessionFactory
    gateway: SourceGateway
    clock: Clock
    visible: frozenset[uuid.UUID] | None = None
    """For a run of a user with a scope (ADR 0020): the only resources a tool may name
    or walk through; None for everything."""


class Tool(ABC):
    name: ClassVar[str]
    description: ClassVar[str]
    Args: ClassVar[type[ToolArgs]]
    read_only: ClassVar[bool] = True

    @abstractmethod
    async def run(self, args: ToolArgs, env: ToolEnv) -> ToolOutput: ...


class ToolRegistrationError(ValueError):
    pass


def _check_field(tool: str, name: str, annotation: Any, metadata: list[Any]) -> None:
    """Allowed argument types: UUID, bool, bounded int, enum. Never free text."""
    if annotation is uuid.UUID or annotation is bool:
        return
    if annotation is int:
        bounded = any(isinstance(m, Ge) for m in metadata) and any(
            isinstance(m, Le) for m in metadata
        )
        if not bounded:
            raise ToolRegistrationError(f"{tool}.{name}: int arguments need ge and le bounds")
        return
    if isinstance(annotation, type) and issubclass(annotation, enum.Enum):
        return
    origin = typing.get_origin(annotation)
    if origin is typing.Literal:
        return
    if origin in (typing.Union, types.UnionType):
        raise ToolRegistrationError(f"{tool}.{name}: optional/union arguments are not allowed")
    raise ToolRegistrationError(f"{tool}.{name}: type {annotation!r} is not allowed")


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    """JSON schema of the arguments."""


@dataclass(slots=True)
class RunScope:
    """Per diagnosis run: who, which resources, how much budget is left."""

    run_id: uuid.UUID
    actor: str
    resource_ids: frozenset[uuid.UUID]
    max_calls: int = budget.MAX_TOOL_CALLS
    visible: frozenset[uuid.UUID] | None = None
    """What the requesting user sees (ADR 0020); None: everything."""
    deadline: float = field(default_factory=lambda: time.monotonic() + budget.MAX_RUN_SECONDS)
    calls: int = 0

    def __post_init__(self) -> None:
        self.max_calls = int(budget.capped(self.max_calls, budget.MAX_TOOL_CALLS))
        latest = time.monotonic() + budget.MAX_RUN_SECONDS
        self.deadline = min(self.deadline, latest)

    @property
    def exhausted(self) -> bool:
        return self.calls >= self.max_calls or time.monotonic() >= self.deadline


@dataclass(frozen=True, slots=True)
class Evidence:
    id: uuid.UUID
    tool: str
    resource_id: uuid.UUID
    source: str
    observed_at: datetime | None
    collected_at: datetime
    content: dict[str, Any]
    content_sha256: str
    truncated: bool
    redactions: int


@dataclass(frozen=True, slots=True)
class ToolCallResult:
    call_id: uuid.UUID
    tool: str
    outcome: ToolOutcome
    error: str | None
    evidence: Evidence | None


def canonical_json(content: Mapping[str, Any]) -> str:
    return json.dumps(content, sort_keys=True, separators=(",", ":"), default=str)


# Lists ordered oldest to newest: truncation drops their oldest entries, not the newest.
_TIME_ORDERED = frozenset({"lines", "changes"})


def _truncate(content: dict[str, Any], limit: int) -> tuple[dict[str, Any], bool]:
    """Shrink the largest list until the JSON fits; then cut long strings."""
    if len(canonical_json(content).encode()) <= limit:
        return content, False
    content = json.loads(canonical_json(content))
    lists = [k for k, v in content.items() if isinstance(v, list)]
    while lists and len(canonical_json(content).encode()) > limit:
        key = max(lists, key=lambda k: len(content[k]))
        if not content[key]:
            break
        content[key] = content[key][1:] if key in _TIME_ORDERED else content[key][:-1]
    if len(canonical_json(content).encode()) > limit:
        content = {
            k: (v[:500] + "…" if isinstance(v, str) and len(v) > 500 else v)
            for k, v in content.items()
        }
    content["truncated"] = True
    return content, True


class ToolRegistry:
    def __init__(self, env: ToolEnv) -> None:
        self._env = env
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        name = type(tool).name
        if tool.read_only is not True:
            raise ToolRegistrationError(f"{name}: only read-only tools can be registered")
        if not name.isidentifier() or name in self._tools:
            raise ToolRegistrationError(f"{name}: invalid or duplicate name")
        args = type(tool).Args
        if not issubclass(args, ToolArgs) or args.model_config.get("extra") != "forbid":
            raise ToolRegistrationError(f"{name}: arguments must extend ToolArgs")
        for field_name, info in args.model_fields.items():
            _check_field(name, field_name, info.annotation, list(info.metadata))
        self._tools[name] = tool

    @property
    def tools(self) -> Mapping[str, Tool]:
        return dict(self._tools)

    def specs(self) -> list[ToolSpec]:
        return [
            ToolSpec(name=n, description=t.description, parameters=t.Args.model_json_schema())
            for n, t in sorted(self._tools.items())
        ]

    async def call(
        self,
        scope: RunScope,
        name: str,
        raw_args: Mapping[str, Any],
        proposed_by: str = "rules",
    ) -> ToolCallResult:
        """``proposed_by`` (``rules`` or ``assistant``) is recorded in the audit entry."""
        started = time.monotonic()
        at = self._env.clock.now()
        scope.calls += 1  # every attempt counts, also refused ones

        async def done(
            outcome: ToolOutcome,
            error: str | None,
            arguments: dict[str, Any] | None,
            output: ToolOutput | None = None,
        ) -> ToolCallResult:
            # Shielded: the call is recorded even if the run is cancelled meanwhile.
            return await asyncio.shield(
                asyncio.to_thread(
                    self._finish,
                    scope,
                    name,
                    at,
                    started,
                    outcome,
                    error,
                    arguments,
                    output,
                    proposed_by,
                )
            )

        tool = self._tools.get(name)
        if tool is None:
            return await done(ToolOutcome.DENIED, "unknown_tool", None)
        try:
            args = tool.Args.model_validate(dict(raw_args))
        except ValidationError as exc:
            fields = sorted({str(e["loc"][0]) for e in exc.errors() if e.get("loc")})
            reason = f"invalid_arguments: {', '.join(fields) or 'shape'}"
            return await done(ToolOutcome.DENIED, reason, None)
        arguments = args.model_dump(mode="json")
        if args.resource_id not in scope.resource_ids:
            return await done(ToolOutcome.DENIED, "out_of_scope", arguments)
        if scope.calls > scope.max_calls or time.monotonic() >= scope.deadline:
            return await done(ToolOutcome.DENIED, "budget_exhausted", arguments)

        remaining = max(0.0, scope.deadline - time.monotonic())
        try:
            async with asyncio.timeout(min(budget.PER_CALL_SECONDS, remaining)):
                env = (
                    self._env
                    if scope.visible is None
                    else replace(self._env, visible=scope.visible)
                )
                output = await tool.run(args, env)
        except ToolUnsupportedError as exc:
            return await done(ToolOutcome.FAILED, f"unsupported: {exc}", arguments)
        except TimeoutError:
            return await done(ToolOutcome.FAILED, "timeout", arguments)
        except asyncio.CancelledError:
            await done(ToolOutcome.FAILED, "cancelled", arguments)
            raise
        except Exception:
            log.exception("tool %s failed", name)
            return await done(ToolOutcome.FAILED, "internal_error", arguments)
        return await done(ToolOutcome.SUCCESS, None, arguments, output)

    def _finish(
        self,
        scope: RunScope,
        name: str,
        at: datetime,
        started: float,
        outcome: ToolOutcome,
        error: str | None,
        arguments: dict[str, Any] | None,
        output: ToolOutput | None,
        proposed_by: str = "rules",
    ) -> ToolCallResult:
        evidence: Evidence | None = None
        with transaction(self._env.factory) as session:
            call = ToolCallRow(
                run_id=scope.run_id,
                tool=name[:64],
                arguments=arguments,
                outcome=outcome,
                error=error,
                started_at=at,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            session.add(call)
            session.flush()
            if output is not None:
                clean, redactions = redact(output.content)
                content, truncated = _truncate(clean, budget.MAX_RESULT_BYTES)
                row = EvidenceRow(
                    run_id=scope.run_id,
                    tool_call_id=call.id,
                    tool=name,
                    resource_id=output.resource_id,
                    source=output.source,
                    observed_at=output.observed_at,
                    collected_at=self._env.clock.now(),
                    content=content,
                    content_sha256=hashlib.sha256(canonical_json(content).encode()).hexdigest(),
                    truncated=truncated,
                    redactions=redactions,
                )
                session.add(row)
                session.flush()
                call.evidence_id = row.id
                evidence = Evidence(
                    id=row.id,
                    tool=row.tool,
                    resource_id=row.resource_id,
                    source=row.source,
                    observed_at=row.observed_at,
                    collected_at=row.collected_at,
                    content=content,
                    content_sha256=row.content_sha256,
                    truncated=truncated,
                    redactions=redactions,
                )
            record(
                session,
                at=at,
                actor=scope.actor,
                action=AuditAction.TOOL_CALL,
                outcome={
                    ToolOutcome.SUCCESS: AuditOutcome.SUCCESS,
                    ToolOutcome.DENIED: AuditOutcome.DENIED,
                    ToolOutcome.FAILED: AuditOutcome.FAILED,
                }[outcome],
                detail=f"{name[:64]}: {error}" if error else name[:64],
                data={
                    "tool": name[:64],
                    "arguments": arguments,
                    "call_id": str(call.id),
                    "proposed_by": proposed_by,
                },
                run_id=scope.run_id,
            )
            return ToolCallResult(
                call_id=call.id, tool=name, outcome=outcome, error=error, evidence=evidence
            )
