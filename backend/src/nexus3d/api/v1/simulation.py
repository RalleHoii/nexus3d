from fastapi import APIRouter, HTTPException

from nexus3d.api.context import AppContext, ContextDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.simulation import (
    SimulationController,
    SimulationFailedError,
    SimulationView,
    UnknownFaultError,
)

router = APIRouter(prefix="/simulation", tags=["simulation"], responses=PROBLEM_RESPONSES)


def _controller(context: AppContext) -> SimulationController:
    if context.simulation is None:
        raise HTTPException(404, "Simulation is not available")
    return context.simulation


@router.get("", operation_id="getSimulation")
def get_simulation(context: ContextDep) -> SimulationView:
    """Faults that can be simulated on the demo source. 404 if simulation is off.

    Simulation only changes what the mock connector reports; it never touches
    real infrastructure.
    """
    return _controller(context).view()


_FAILED = "The simulation changed, but applying it failed; see server logs"


@router.put("/faults/{name}", operation_id="activateFault")
async def activate_fault(name: str, context: ContextDep) -> SimulationView:
    try:
        return await _controller(context).activate(name)
    except UnknownFaultError:
        raise HTTPException(404, "Unknown fault") from None
    except SimulationFailedError:
        raise HTTPException(503, _FAILED) from None


@router.delete("/faults/{name}", operation_id="deactivateFault")
async def deactivate_fault(name: str, context: ContextDep) -> SimulationView:
    try:
        return await _controller(context).deactivate(name)
    except UnknownFaultError:
        raise HTTPException(404, "Unknown fault") from None
    except SimulationFailedError:
        raise HTTPException(503, _FAILED) from None


@router.delete("/faults", operation_id="clearFaults")
async def clear_faults(context: ContextDep) -> SimulationView:
    try:
        return await _controller(context).clear()
    except SimulationFailedError:
        raise HTTPException(503, _FAILED) from None
