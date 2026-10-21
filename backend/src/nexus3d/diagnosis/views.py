import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel

from nexus3d.diagnosis.report import Report
from nexus3d.domain import RunState, TargetKind, ToolOutcome, Verdict


class AssistantView(BaseModel):
    provider: str
    model: str
    """Configured model."""
    served_by: str | None
    """Model that answered, when known (may differ after a server-side fallback)."""
    failure: str | None
    """Why the AI stage did not produce the report; the rule-based report is shown then."""
    turns: int
    input_tokens: int
    output_tokens: int


class RunView(BaseModel):
    id: uuid.UUID
    target_kind: TargetKind
    target_id: uuid.UUID
    target_name: str
    state: RunState
    verdict: Verdict | None
    failure: str | None
    requested_by: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    tool_calls: int
    simulated: bool
    assistant: AssistantView | None
    """None when the report is rule-based only."""


class EvidenceView(BaseModel):
    id: uuid.UUID
    tool: str
    resource_id: uuid.UUID
    resource_name: str | None
    source: str
    observed_at: datetime | None
    collected_at: datetime
    content: dict[str, Any]
    content_sha256: str
    truncated: bool
    redactions: int


class ToolCallView(BaseModel):
    id: uuid.UUID
    tool: str
    arguments: dict[str, Any] | None
    outcome: ToolOutcome
    error: str | None
    started_at: datetime
    duration_ms: int
    evidence_id: uuid.UUID | None


class RunDetailView(RunView):
    report: Report | None
    evidence: list[EvidenceView]
    calls: list[ToolCallView]
