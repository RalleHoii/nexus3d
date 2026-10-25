"""Whether a newer release exists (ADR 0032), for administrators."""

import asyncio
from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from nexus3d import __version__
from nexus3d.api.context import AppContext, ContextDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import AdminDep
from nexus3d.api.v1.changes import Changed, apply_change
from nexus3d.updates import UpdateChecker, newer

router = APIRouter(prefix="/updates", tags=["updates"], responses=PROBLEM_RESPONSES)


class UpdateView(BaseModel):
    enabled: bool
    """Nexus3d asks GitHub once a day."""
    pinned: bool
    """Set by the operator (``NEXUS3D_UPDATE_CHECK``)."""
    current: str
    latest: str | None
    newer: bool
    url: str | None
    """The release's page at GitHub (only of this repository)."""
    checked_at: datetime | None
    failed: bool


class UpdateSwitch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


def _checker(context: AppContext) -> UpdateChecker:
    if context.updates is None:
        raise HTTPException(503, "The update check is not running")
    return context.updates


async def _view(checker: UpdateChecker) -> UpdateView:
    status = checker.status
    latest = status.latest
    return UpdateView(
        enabled=await asyncio.to_thread(checker.enabled),
        pinned=checker.pinned is not None,
        current=__version__,
        latest=latest.version if latest else None,
        newer=bool(latest and newer(latest.version)),
        url=latest.url if latest else None,
        checked_at=status.checked_at,
        failed=status.failed,
    )


@router.get("", operation_id="getUpdates")
async def get_updates(context: ContextDep, user: AdminDep) -> UpdateView:
    return await _view(_checker(context))


@router.put("", operation_id="setUpdates")
async def set_updates(body: UpdateSwitch, context: ContextDep, user: AdminDep) -> UpdateView:
    """Ask GitHub once a day for a newer release, or not. Asking sends nothing about
    this installation; on, it asks at once."""
    checker = _checker(context)
    if checker.pinned is not None:
        raise HTTPException(409, "The update check is set by the operator (NEXUS3D_UPDATE_CHECK)")
    await apply_change(
        context,
        user,
        lambda p, _: Changed(
            p.model_copy(update={"update_check": body.enabled}),
            f"update check {'switched on' if body.enabled else 'switched off'}",
        ),
        reconfigure=False,
    )
    if body.enabled:
        await checker.check()
    return await _view(checker)
