"""Version 1 of the HTTP API, mounted at ``/api/v1``."""

from fastapi import APIRouter

from nexus3d.api.v1 import health, incidents, inventory, simulation

router = APIRouter(prefix="/api/v1")
router.include_router(health.router)
router.include_router(inventory.router)
router.include_router(incidents.router)
router.include_router(simulation.router)
