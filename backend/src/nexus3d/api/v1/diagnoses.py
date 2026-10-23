import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel

from nexus3d.api import scope
from nexus3d.api.context import AppContext, ContextDep, SessionDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import OperatorDep, UserDep
from nexus3d.diagnosis.service import DiagnosisService, TooManyRunsError
from nexus3d.diagnosis.views import RunDetailView, RunView
from nexus3d.domain import TargetKind

router = APIRouter(prefix="/diagnoses", tags=["diagnosis"], responses=PROBLEM_RESPONSES)


class StartRequest(BaseModel):
    target_kind: TargetKind
    target_id: uuid.UUID
    use_assistant: bool = True
    """Let the configured AI assistant write the report (ignored when none is configured)."""


class AssistantInfo(BaseModel):
    """What the AI assistant is and what it receives, shown before it is used."""

    enabled: bool
    provider: str
    model: str | None
    endpoint: str | None
    """Host that receives the data."""
    sends: list[str]
    zero_retention: bool = False
    """OpenRouter routes the requests only to endpoints without data retention."""
    switched_off: bool = False
    """AI is switched off in this console (ADR 0026): show nothing of it."""


SENT_DATA = [
    "The name of the investigated resource or incident",
    "Names, types and zones of the resources in the investigation's scope",
    "Collected evidence after redaction: status signals, dependencies, status changes and "
    "log lines (secrets in known formats are removed)",
    "The rule-based pre-assessment and the outcome of each check, including error codes",
]


def _service(context: AppContext) -> DiagnosisService:
    service: DiagnosisService = context.diagnosis
    return service


@router.post(
    "",
    operation_id="startDiagnosis",
    status_code=status.HTTP_202_ACCEPTED,
    responses={429: PROBLEM_RESPONSES[404]},
)
async def start_diagnosis(
    body: StartRequest, context: ContextDep, session: SessionDep, user: OperatorDep
) -> RunView:
    """Start a read-only investigation in the user's area. Poll the run until it is no
    longer active."""
    visible = scope.visible_ids(session, user)
    session.rollback()
    try:
        run = await _service(context).start(
            body.target_kind,
            body.target_id,
            user.username,
            use_assistant=body.use_assistant,
            visible=None if visible is None else frozenset(visible),
            area=user.zones,
        )
    except TooManyRunsError:
        raise HTTPException(429, "Too many investigations in progress") from None
    if run is None:
        raise HTTPException(404, "Target not found")
    return run


@router.get("/assistant", operation_id="getAssistant")
def get_assistant(context: ContextDep) -> AssistantInfo:
    """The configured AI assistant. API keys are never returned."""
    provider = _service(context).assistant
    if provider is None:
        return AssistantInfo(
            enabled=False,
            provider="none",
            model=None,
            endpoint=None,
            sends=[],
            switched_off=not context.live.ai_enabled,
        )
    d = provider.disclosure
    return AssistantInfo(
        enabled=True,
        provider=d.provider,
        model=d.model,
        endpoint=d.endpoint,
        sends=SENT_DATA,
        zero_retention=d.zero_retention,
    )


@router.get("", operation_id="listDiagnoses")
def list_diagnoses(
    context: ContextDep,
    session: SessionDep,
    user: UserDep,
    target_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[RunView]:
    """Newest first; runs that examined only what the user sees."""
    return _service(context).list(target_id, limit, user.zones)


@router.get("/{run_id}", operation_id="getDiagnosis")
def get_diagnosis(
    run_id: uuid.UUID, context: ContextDep, session: SessionDep, user: UserDep
) -> RunDetailView:
    run = _service(context).get(run_id, user.zones)
    if run is None:
        raise HTTPException(404, "Diagnosis not found")
    return run


@router.post("/{run_id}/cancel", operation_id="cancelDiagnosis")
async def cancel_diagnosis(
    run_id: uuid.UUID, context: ContextDep, session: SessionDep, user: OperatorDep
) -> RunView:
    if _service(context).get(run_id, user.zones) is None:
        raise HTTPException(404, "Diagnosis not found")
    session.rollback()
    run = await _service(context).cancel(run_id, user.username)
    if run is None:
        raise HTTPException(404, "Diagnosis not found")
    return run
