from fastapi import APIRouter, HTTPException

from nexus3d.api.context import AppContext, ContextDep, SessionDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import CurrentUser, OperatorDep, UserDep
from nexus3d.audit.log import record
from nexus3d.domain import AuditAction, AuditOutcome
from nexus3d.simulation import (
    SimulationController,
    SimulationFailedError,
    SimulationView,
    UnknownFaultError,
)

router = APIRouter(prefix="/simulation", tags=["simulation"], responses=PROBLEM_RESPONSES)


def _controller(context: AppContext, user: CurrentUser) -> SimulationController:
    """The demo's faults name resources of every zone: only for users who see all."""
    if context.live.simulation is None or not user.everything:
        raise HTTPException(404, "Simulation is not available")
    return context.live.simulation


@router.get("", operation_id="getSimulation")
def get_simulation(context: ContextDep, user: UserDep) -> SimulationView:
    """Faults that can be simulated on the demo source. 404 if simulation is off.

    Simulation only changes what the mock connector reports; it never touches
    real infrastructure.
    """
    return _controller(context, user).view()


_FAILED = "The simulation changed, but applying it failed; see server logs"


def _audit(session: SessionDep, context: AppContext, user: OperatorDep, detail: str) -> None:
    record(
        session,
        at=context.clock.now(),
        actor=user.username,
        action=AuditAction.SIMULATION_CHANGED,
        outcome=AuditOutcome.SUCCESS,
        detail=detail,
    )
    session.commit()


@router.put("/faults/{name}", operation_id="activateFault")
async def activate_fault(
    name: str, context: ContextDep, session: SessionDep, user: OperatorDep
) -> SimulationView:
    try:
        view = await _controller(context, user).activate(name)
        _audit(session, context, user, f"started fault {name}")
        return view
    except UnknownFaultError:
        raise HTTPException(404, "Unknown fault") from None
    except SimulationFailedError:
        raise HTTPException(503, _FAILED) from None


@router.delete("/faults/{name}", operation_id="deactivateFault")
async def deactivate_fault(
    name: str, context: ContextDep, session: SessionDep, user: OperatorDep
) -> SimulationView:
    try:
        view = await _controller(context, user).deactivate(name)
        _audit(session, context, user, f"stopped fault {name}")
        return view
    except UnknownFaultError:
        raise HTTPException(404, "Unknown fault") from None
    except SimulationFailedError:
        raise HTTPException(503, _FAILED) from None


@router.delete("/faults", operation_id="clearFaults")
async def clear_faults(
    context: ContextDep, session: SessionDep, user: OperatorDep
) -> SimulationView:
    try:
        view = await _controller(context, user).clear()
        _audit(session, context, user, "stopped all faults")
        return view
    except SimulationFailedError:
        raise HTTPException(503, _FAILED) from None
