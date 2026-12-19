"""Deterministic baseline investigation (no LLM).

Plan: dependencies of the entry resource -> live status of the entry and of every
dependency that does not look healthy -> logs and recent changes of the most
likely causes. Assessment: a failing resource with no failing dependency is a
candidate cause; candidates are ranked by severity, by how many other failures
they explain (topology) and by corroborating evidence (error logs, a recent
change). Every statement in the report cites the evidence it rests on.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus3d.diagnosis.report import Cause, Check, Finding, Report
from nexus3d.domain import (
    Confidence,
    FindingKind,
    IncidentState,
    ResourceType,
    Status,
    TargetKind,
    ToolOutcome,
    Verdict,
)
from nexus3d.incidents.detection import DependencyGraph, dependency_closure, load_graph
from nexus3d.incidents.models import IncidentMemberRow, IncidentRow
from nexus3d.inventory.models import ResourceRow
from nexus3d.inventory.status import overall_status
from nexus3d.tools import budget
from nexus3d.tools.registry import Evidence, RunScope, ToolCallResult, ToolRegistry

FAILING = (Status.DOWN, Status.DEGRADED)
_SEVERITY = {
    Status.DOWN: 2,
    Status.DEGRADED: 1,
    Status.UNKNOWN: 0,
    Status.HEALTHY: 0,
    Status.NONE: 0,
    Status.MISCONFIGURED: 0,
}
_PROBLEM_LEVELS = {"warning", "error", "critical"}
SIMULATION_NOTE = (
    "Part of the evidence comes from a fault simulation, not from real infrastructure."
)
READ_ONLY_STEP = "Nexus3d only reads: any change has to be made by you."
MAX_STATUS_CHECKS = 10
MAX_DEEP_CHECKS = 3
SCOPE_DEPTH = 4


class Cancelled(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Target:
    kind: TargetKind
    id: uuid.UUID
    name: str
    entry: uuid.UUID
    """Resource the investigation starts from (the symptom)."""
    focus: tuple[uuid.UUID, ...]


def resolve_target(
    session: Session,
    kind: TargetKind,
    target_id: uuid.UUID,
    visible: frozenset[uuid.UUID] | None = None,
) -> Target | None:
    """The target; for a user with a scope (``visible``), an incident is investigated
    from its members in that scope only (ADR 0020)."""
    if kind is TargetKind.RESOURCE:
        row = session.get(ResourceRow, target_id)
        if row is None or row.removed_at is not None:
            return None
        return Target(kind, row.id, row.name, row.id, (row.id,))
    incident = session.get(IncidentRow, target_id)
    if incident is None:
        return None
    members = [
        m.resource_id
        for m in session.scalars(
            select(IncidentMemberRow).where(IncidentMemberRow.incident_id == incident.id)
        )
        if (incident.state is IncidentState.RESOLVED or m.status in FAILING)
        and (visible is None or m.resource_id in visible)
    ]
    if not members:
        return None
    graph = load_graph(session)
    # Start from the most downstream member: its dependencies cover the others.
    entry = max(members, key=lambda m: (len(dependency_closure(graph, m)), str(m)))
    return Target(kind, incident.id, incident.title, entry, tuple(members))


def build_scope(session: Session, target: Target) -> frozenset[uuid.UUID]:
    graph = load_graph(session)
    present = {
        r.id for r in session.scalars(select(ResourceRow).where(ResourceRow.removed_at.is_(None)))
    }
    ordered: list[uuid.UUID] = []
    frontier = [target.entry, *target.focus]
    for _ in range(SCOPE_DEPTH + 1):
        nxt: list[uuid.UUID] = []
        for node in frontier:
            if node in ordered or node not in present:
                continue
            ordered.append(node)
            nxt += sorted(graph.depends_on.get(node, ()), key=str)
        frontier = nxt
    return frozenset(ordered[: budget.MAX_SCOPE])


@dataclass
class Investigation:
    registry: ToolRegistry
    scope: RunScope
    cancelled: Callable[[], bool]
    calls: list[tuple[ToolCallResult, uuid.UUID | None]] = field(default_factory=list)
    """Every attempt in order, with the resource it was about (None if not resolvable)."""

    async def call(self, tool: str, resource_id: uuid.UUID, **params: int) -> Evidence | None:
        result = await self.call_raw(tool, {"resource_id": str(resource_id), **params}, resource_id)
        return result.evidence

    async def call_raw(
        self,
        tool: str,
        arguments: dict[str, Any],
        resource_id: uuid.UUID | None,
        proposed_by: str = "rules",
    ) -> ToolCallResult:
        """A call as proposed (e.g. by a model); the registry validates everything."""
        if self.cancelled():
            raise Cancelled
        result = await self.registry.call(self.scope, tool, arguments, proposed_by)
        self.calls.append((result, resource_id))
        return result

    @property
    def exhausted(self) -> bool:
        return any(r.error == "budget_exhausted" for r, _ in self.calls)


def mentions_simulated(value: Any) -> bool:
    if isinstance(value, dict):
        return value.get("simulated") is True or any(mentions_simulated(v) for v in value.values())
    if isinstance(value, list):
        return any(mentions_simulated(v) for v in value)
    return False


def status_of(evidence: Evidence | None) -> Status:
    if evidence is None:
        return Status.UNKNOWN
    statuses = [Status(s["status"]) for s in evidence.content.get("signals", [])]
    return overall_status(statuses)


def _short(text: Any, limit: int = 160) -> str:
    value = str(text)
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _signals_text(evidence: Evidence) -> str:
    parts = [
        f"{s['signal']} {s['status']}"
        + (f" ({_short(s['detail'], 100)})" if s.get("detail") else "")
        for s in evidence.content.get("signals", [])
        if s["status"] != "healthy"
    ]
    return "; ".join(parts) or "no failing signal"


_NEXT_STEPS: dict[ResourceType, list[str]] = {
    ResourceType.DATABASE: [
        "Check whether the {name} server process is running and accepts connections.",
        "Read {name}'s own log from just before the first error.",
        "Check free disk space and recent restarts on the host that runs {name}.",
    ],
    ResourceType.HOST: [
        "Check {name}'s disk, memory and CPU usage and its system log.",
        "Check which services on {name} were restarted or changed recently.",
    ],
    ResourceType.CERTIFICATE: [
        "Check the expiry date of {name} and why automatic renewal failed (ACME client log).",
    ],
    ResourceType.PROXY: [
        "Compare {name}'s current routing configuration with the last working version.",
        "Check recent deploys that changed labels or routes read by {name}.",
    ],
    ResourceType.NETWORK: [
        "Check the tunnel status on every peer of {name} and recent network changes.",
    ],
    ResourceType.DNS_RECORD: [
        "Check the value and propagation of {name} with an external resolver.",
    ],
    ResourceType.DEVICE: [
        "Check {name}'s power, cabling and link lights, and its own status page or log.",
        "Check whether {name} received a firmware update or configuration change recently.",
    ],
}
_DEFAULT_STEPS = [
    "Check {name}'s state, restart count and recent deploys.",
    "Read {name}'s log from just before the first error.",
]


async def investigate(
    inv: Investigation, session_factory: Callable[[], Session], target: Target
) -> Report:
    with session_factory() as session:
        graph: DependencyGraph = load_graph(session)
        rows = {r.id: r for r in session.scalars(select(ResourceRow))}
    seen = inv.scope.visible
    # A resource outside the user's area is never named (ADR 0020).
    names = {rid: r.name for rid, r in rows.items() if seen is None or rid in seen}

    def name(rid: uuid.UUID | None) -> str:
        return names.get(rid, "unknown resource") if rid else "unknown resource"

    # 1. Topology around the entry point, 2. live status of the entry point.
    deps = await inv.call("list_dependencies", target.entry, depth=3)
    status: dict[uuid.UUID, Evidence | None] = {
        target.entry: await inv.call("check_status", target.entry)
    }

    # 3. Live status of every dependency (and incident member) that does not look healthy.
    suspicious: list[uuid.UUID] = []
    if deps is not None:
        for d in sorted(deps.content["depends_on"], key=lambda d: (d["hops"], d["name"])):
            if d["status"] != "healthy":
                suspicious.append(uuid.UUID(d["resource_id"]))
    suspicious += [m for m in target.focus if m != target.entry]
    for rid in dict.fromkeys(suspicious):
        if len(status) >= MAX_STATUS_CHECKS or rid not in inv.scope.resource_ids:
            continue
        status[rid] = await inv.call("check_status", rid)

    current = {rid: status_of(ev) for rid, ev in status.items()}
    failing = {rid for rid, s in current.items() if s in FAILING}
    unknown = sorted((rid for rid, s in current.items() if s is Status.UNKNOWN), key=name)
    closure = {rid: dependency_closure(graph, rid) for rid in failing}

    # 4. Candidates: failing resources none of whose dependencies fail, except ones they
    # are in a dependency cycle with (those fail together).
    candidates = [
        c for c in failing if all(c in closure[f] for f in closure[c] & failing)
    ] or sorted(failing, key=name)
    explains = {c: {f for f in failing if f != c and c in closure[f]} for c in candidates}

    def base_rank(c: uuid.UUID) -> tuple[int, int]:
        return (_SEVERITY[current[c]], len(explains[c]))

    candidates.sort(key=lambda c: (-base_rank(c)[0], -base_rank(c)[1], name(c)))

    # 5. Corroboration for the most likely candidates.
    logs: dict[uuid.UUID, Evidence | None] = {}
    changes: dict[uuid.UUID, Evidence | None] = {}
    for c in candidates[:MAX_DEEP_CHECKS]:
        logs[c] = await inv.call("read_logs", c, window_minutes=60, limit=50)
        changes[c] = await inv.call("recent_changes", c, window_minutes=60)

    def problem_lines(c: uuid.UUID) -> list[dict[str, Any]]:
        ev = logs.get(c)
        lines = ev.content.get("lines", []) if ev else []
        return [line for line in lines if line.get("level") in _PROBLEM_LEVELS]

    def failing_changes(c: uuid.UUID) -> list[dict[str, Any]]:
        ev = changes.get(c)
        items = ev.content.get("changes", []) if ev else []
        return [ch for ch in items if ch.get("to") in ("down", "degraded")]

    def corroboration(c: uuid.UUID) -> int:
        return int(bool(problem_lines(c))) + int(bool(failing_changes(c)))

    candidates.sort(key=lambda c: (-base_rank(c)[0], -base_rank(c)[1], -corroboration(c), name(c)))

    simulated = any(
        mentions_simulated(ev.content)
        for ev in [deps, *status.values(), *logs.values(), *changes.values()]
        if ev
    )
    checks = [
        Check(
            tool=r.tool,
            resource_id=rid,
            resource_name=name(rid),
            outcome=r.outcome,
            error=r.error,
            evidence_id=r.evidence.id if r.evidence else None,
        )
        for r, rid in inv.calls
    ]
    missing = [f"No fresh status for {name(rid)}." for rid in unknown]
    missing += [
        f"Logs of {name(r_id)} are not available ({r.error})."
        for r, r_id in inv.calls
        if r.tool == "read_logs" and r.outcome is ToolOutcome.FAILED
    ]
    uncertainties: list[str] = []
    if simulated:
        uncertainties.append(SIMULATION_NOTE)
    if inv.exhausted:
        uncertainties.append("The tool budget ran out; some checks were not made.")

    findings: list[Finding] = []
    for rid in sorted(failing, key=lambda r: (-_SEVERITY[current[r]], name(r))):
        ev = status[rid]
        if ev is not None:
            findings.append(
                Finding(
                    kind=FindingKind.FACT,
                    statement=_short(
                        f"{name(rid)} is {current[rid].value}: {_signals_text(ev)}", 480
                    ),
                    evidence_ids=[ev.id],
                )
            )

    entry_status = current[target.entry]
    # The symptom itself must fail; a failing dependency of a healthy resource is not
    # the cause of anything the user asked about.
    symptoms = {target.entry, *target.focus}
    if not (symptoms & failing):
        if entry_status is Status.UNKNOWN:
            summary = f"{name(target.entry)} has no fresh status; nothing can be concluded."
        elif failing:
            listed = ", ".join(sorted(name(f) for f in failing))
            summary = (
                f"No failure found: {name(target.entry)} reports {entry_status.value}. "
                f"Some of its dependencies are failing ({listed}) without affecting it so far."
            )
        else:
            summary = (
                f"No failure found: {name(target.entry)} reports {entry_status.value} and none "
                "of its checked dependencies is failing."
            )
        return Report(
            verdict=Verdict.INCONCLUSIVE,
            confidence=Confidence.LOW,
            summary=summary,
            affected_resource_ids=[target.entry],
            causes=[],
            findings=findings,
            checks=checks,
            uncertainties=uncertainties,
            next_steps=[
                "If users still see a problem, check what Nexus3d does not model "
                "(e.g. the client side)."
            ],
            missing_data=missing,
        )

    top = candidates[0]
    unexplained = failing - {top} - explains[top]
    tie = (
        len(candidates) > 1
        and base_rank(candidates[1]) == base_rank(top)
        and corroboration(candidates[1]) == corroboration(top)
    )
    corroborated = corroboration(top) > 0
    if not tie and corroborated and not unexplained:
        verdict, confidence = Verdict.IDENTIFIED, Confidence.HIGH
    elif not tie:
        verdict, confidence = Verdict.PROBABLE, Confidence.MEDIUM
    else:
        verdict, confidence = Verdict.PROBABLE, Confidence.LOW
        uncertainties.append(
            f"{name(top)} and {name(candidates[1])} are equally likely from the available evidence."
        )
    if unexplained:
        uncertainties.append(
            "Not explained by the top cause: "
            + ", ".join(sorted(name(u) for u in unexplained))
            + "."
        )
    uncertainties.append(
        "Causality is inferred from the dependency topology and timing; the failure mechanism "
        "itself was not observed."
    )

    causes: list[Cause] = []
    for rank, c in enumerate(candidates[:3], start=1):
        cited = [ev.id for ev in (status.get(c), logs.get(c), changes.get(c), deps) if ev]
        dependents = ", ".join(sorted(name(f) for f in explains[c])) or "no other checked resource"
        lines = problem_lines(c)
        reason = (
            f"{name(c)} is {current[c].value} and has no failing dependency; "
            f"failing resources depending on it: {dependents}."
        )
        if lines:
            reason += f" Its log reports: “{_short(lines[-1]['message'], 140)}”."
        causes.append(
            Cause(
                resource_id=c,
                resource_name=name(c),
                rank=rank,
                explanation=_short(reason, 490),
                evidence_ids=cited,
            )
        )

        if deps is not None and c != target.entry:
            relation = next(
                (d for d in deps.content["depends_on"] if d["resource_id"] == str(c)), None
            )
            if relation:
                findings.append(
                    Finding(
                        kind=FindingKind.FACT,
                        statement=_short(
                            f"{name(target.entry)} depends on {name(c)} "
                            f"({relation['relation']}, {relation['hops']} hop(s)).",
                            480,
                        ),
                        evidence_ids=[deps.id],
                    )
                )
        if lines and (ev := logs.get(c)):
            for line in lines[-3:]:
                findings.append(
                    Finding(
                        kind=FindingKind.FACT,
                        statement=_short(
                            f"{name(c)} logged {line['level']} at {line['at']}: "
                            f"“{_short(line['message'], 200)}”",
                            480,
                        ),
                        evidence_ids=[ev.id],
                    )
                )
        if (ch := failing_changes(c)) and (ev := changes.get(c)):
            first = ch[0]
            findings.append(
                Finding(
                    kind=FindingKind.FACT,
                    statement=(
                        f"{name(c)} changed from {first['from']} to {first['to']} at {first['at']}."
                    ),
                    evidence_ids=[ev.id],
                )
            )

    if explains[top]:
        findings.append(
            Finding(
                kind=FindingKind.HYPOTHESIS,
                statement=_short(
                    f"The failure of {name(top)} likely causes the failures of "
                    + ", ".join(sorted(name(f) for f in explains[top]))
                    + ".",
                    480,
                ),
                evidence_ids=[ev.id for ev in (status.get(top), deps) if ev],
            )
        )

    kind = rows[top].type if top in rows else None
    steps = (
        [s.format(name=name(top)) for s in _NEXT_STEPS.get(kind, _DEFAULT_STEPS)] if kind else []
    )
    steps.append(READ_ONLY_STEP)
    verb = "is the cause" if verdict is Verdict.IDENTIFIED else "is the most likely cause"
    summary = _short(
        f"{name(top)} ({current[top].value}) {verb} of the problem with {target.name}"
        + (
            f"; it explains {len(explains[top])} other failing resource(s)."
            if explains[top]
            else "."
        ),
        990,
    )
    return Report(
        verdict=verdict,
        confidence=confidence,
        summary=summary,
        affected_resource_ids=sorted(failing | {target.entry}, key=str),
        causes=causes,
        findings=findings,
        checks=checks,
        uncertainties=uncertainties,
        next_steps=steps,
        missing_data=missing,
    )
