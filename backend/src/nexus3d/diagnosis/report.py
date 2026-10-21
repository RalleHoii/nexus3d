"""Report schema and the server-side citation check.

Every factual statement must cite evidence collected by the same run. The check
runs on every report, whoever wrote it (the rules or a model): uncited facts become
hypotheses, references to unknown evidence are dropped, a cause must cite evidence
about itself, and a verdict of ``identified`` needs a cited cause.
"""

import uuid
from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict, Field

from nexus3d.domain import Confidence, FindingKind, ToolOutcome, Verdict

# Defaults only help whoever writes a report; a served report always has every field.
_SERVED_IN_FULL = ConfigDict(json_schema_serialization_defaults_required=True)


class Finding(BaseModel):
    model_config = _SERVED_IN_FULL

    kind: FindingKind
    statement: str = Field(max_length=500)
    evidence_ids: list[uuid.UUID] = Field(default_factory=list)


class Cause(BaseModel):
    model_config = _SERVED_IN_FULL

    resource_id: uuid.UUID
    resource_name: str
    rank: int = Field(ge=1)
    explanation: str = Field(max_length=500)
    evidence_ids: list[uuid.UUID] = Field(default_factory=list)


class Check(BaseModel):
    tool: str
    resource_id: uuid.UUID | None
    resource_name: str | None
    outcome: ToolOutcome
    error: str | None
    evidence_id: uuid.UUID | None


class Report(BaseModel):
    model_config = _SERVED_IN_FULL

    author: str = Field(
        default="rules",
        description="``rules`` for the deterministic report, else ``provider:model``.",
    )
    verdict: Verdict
    confidence: Confidence
    summary: str = Field(max_length=1000)
    affected_resource_ids: list[uuid.UUID]
    causes: list[Cause]
    findings: list[Finding]
    checks: list[Check]
    uncertainties: list[str]
    next_steps: list[str] = Field(description="Suggestions only; Nexus3d never acts on them.")
    missing_data: list[str]
    validation_notes: list[str] = Field(
        default_factory=list, description="Corrections made by the citation check."
    )


def validate_report(report: Report, evidence: Mapping[uuid.UUID, uuid.UUID]) -> Report:
    """``evidence`` maps the id of every evidence item of the run to its resource."""
    evidence_ids = evidence.keys()
    notes: list[str] = []
    findings: list[Finding] = []
    for finding in report.findings:
        cited = [e for e in finding.evidence_ids if e in evidence_ids]
        if len(cited) != len(finding.evidence_ids):
            notes.append(f"Removed references to unknown evidence from: {finding.statement!r}")
        kind = finding.kind
        if kind is FindingKind.FACT and not cited:
            kind = FindingKind.HYPOTHESIS
            notes.append(f"No evidence cited, marked as hypothesis: {finding.statement!r}")
        findings.append(finding.model_copy(update={"kind": kind, "evidence_ids": cited}))

    causes: list[Cause] = []
    for cause in sorted(report.causes, key=lambda c: c.rank):
        cited = [e for e in cause.evidence_ids if e in evidence_ids]
        if len(cited) != len(cause.evidence_ids):
            notes.append(f"Removed references to unknown evidence from cause {cause.resource_name}")
        if not any(evidence[e] == cause.resource_id for e in cited):
            notes.append(f"Removed cause {cause.resource_name}: no evidence about it is cited")
            continue
        causes.append(cause.model_copy(update={"evidence_ids": cited, "rank": len(causes) + 1}))

    checks: list[Check] = []
    for check in report.checks:
        if check.evidence_id is not None and check.evidence_id not in evidence_ids:
            notes.append(f"Removed a reference to unknown evidence from check {check.tool}")
            check = check.model_copy(update={"evidence_id": None})
        checks.append(check)

    verdict, confidence = report.verdict, report.confidence
    top = causes[0] if causes else None  # the best-ranked cause
    if verdict is not Verdict.INCONCLUSIVE and top is None:
        verdict, confidence = Verdict.INCONCLUSIVE, Confidence.LOW
        notes.append("Verdict lowered to inconclusive: no cause given")

    return report.model_copy(
        update={
            "findings": findings,
            "causes": causes,
            "checks": checks,
            "verdict": verdict,
            "confidence": confidence,
            "validation_notes": [*report.validation_notes, *notes],
        }
    )
