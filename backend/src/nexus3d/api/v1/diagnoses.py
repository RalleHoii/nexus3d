import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel

from nexus3d.api.context import AppContext, ContextDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import UserDep
from nexus3d.diagnosis.service import DiagnosisService, TooManyRunsError
from nexus3d.diagnosis.views import RunDetailView, RunView
from nexus3d.domain import TargetKind

router = APIRouter(prefix="/diagnoses", tags=["diagnosis"], responses=PROBLEM_RESPONSES)


class StartRequest(BaseModel):
    target_kind: TargetKind
    target_id: uuid.UUID


def _service(context: AppContext) -> DiagnosisService:
    service: DiagnosisService = context.diagnosis
    return service


@router.post(
    "",
    operation_id="startDiagnosis",
    status_code=status.HTTP_202_ACCEPTED,
    responses={429: PROBLEM_RESPONSES[404]},
)
async def start_diagnosis(body: StartRequest, context: ContextDep, user: UserDep) -> RunView:
    """Start a read-only investigation. Poll the run until it is no longer active."""
    try:
        run = await _service(context).start(body.target_kind, body.target_id, user.username)
    except TooManyRunsError:
        raise HTTPException(429, "Too many investigations in progress") from None
    if run is None:
        raise HTTPException(404, "Target not found")
    return run


@router.get("", operation_id="listDiagnoses")
def list_diagnoses(
    context: ContextDep,
    target_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[RunView]:
    """Newest first."""
    return _service(context).list(target_id, limit)


@router.get("/{run_id}", operation_id="getDiagnosis")
def get_diagnosis(run_id: uuid.UUID, context: ContextDep) -> RunDetailView:
    run = _service(context).get(run_id)
    if run is None:
        raise HTTPException(404, "Diagnosis not found")
    return run


@router.post("/{run_id}/cancel", operation_id="cancelDiagnosis")
async def cancel_diagnosis(run_id: uuid.UUID, context: ContextDep, user: UserDep) -> RunView:
    run = await _service(context).cancel(run_id, user.username)
    if run is None:
        raise HTTPException(404, "Diagnosis not found")
    return run
