"""Version 1 of the HTTP API, mounted at ``/api/v1``."""

from fastapi import APIRouter, Depends

from nexus3d.api.security import require_account, require_user
from nexus3d.api.v1 import (
    account,
    agents,
    alerts,
    appearance,
    audit,
    auth,
    backups,
    chats,
    diagnoses,
    health,
    history,
    incidents,
    inventory,
    load,
    manage,
    proposals,
    push,
    rehearsals,
    settings,
    simulation,
    updates,
    users,
    zones,
)

router = APIRouter(prefix="/api/v1")
# Open: health checks and signing in.
router.include_router(health.router)
router.include_router(auth.router)
# The installation's theme, also before signing in (ADR 0018).
router.include_router(appearance.router)
# Agents sign a challenge instead of a session (ADR 0025).
router.include_router(agents.connect_router)
# Everything else requires a signed-in user (and a CSRF token for changes).
protected = APIRouter(dependencies=[Depends(require_user)])
protected.include_router(inventory.router)
protected.include_router(load.router)
protected.include_router(history.router)
protected.include_router(incidents.router)
protected.include_router(simulation.router)
protected.include_router(rehearsals.router)
protected.include_router(audit.router)
protected.include_router(diagnoses.router)
protected.include_router(settings.router)
protected.include_router(manage.router)
protected.include_router(zones.router)
protected.include_router(users.router)
protected.include_router(alerts.router)
protected.include_router(proposals.router)
protected.include_router(agents.router)
protected.include_router(backups.router)
protected.include_router(chats.router)
protected.include_router(updates.router)
protected.include_router(push.router)
router.include_router(protected)
# One's own account: also while an administrator still has to set up a second factor.
own = APIRouter(dependencies=[Depends(require_account)])
own.include_router(account.router)
router.include_router(own)
