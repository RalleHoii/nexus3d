"""Automatic copies of the database, set in the console (phase 2 plan §9.2): how often,
how many stay, in which folder; a copy now; the copies.

A copy holds every account's password hash, so it is not offered for download: it
stays in the folder (which can be a mount elsewhere). Putting a copy back needs the
console stopped (``nexus3d restore``): it is not offered here either."""

import asyncio
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from nexus3d.api.context import AppContext, ContextDep, SessionDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import AdminDep, CurrentUser
from nexus3d.api.v1.changes import Changed, apply_change, first_error
from nexus3d.audit.log import record
from nexus3d.backup import BackupError, BackupService, copies, usable_directory
from nexus3d.config import BACKUP_INTERVALS, every
from nexus3d.domain import AuditAction, AuditOutcome
from nexus3d.preferences.store import BackupPreference, Preferences

router = APIRouter(prefix="/backups", tags=["backups"], responses=PROBLEM_RESPONSES)


class BackupCopy(BaseModel):
    name: str
    at: datetime
    bytes: int


class BackupStatus(BaseModel):
    available: bool
    """Copies need a SQLite database file."""
    database: str | None
    """The one database Nexus3d keeps everything in."""
    database_bytes: int
    directory: str | None
    """Where the copies go now."""
    interval_hours: float
    """0: no automatic copies."""
    keep: int
    pinned: bool
    """Set by the operator (``NEXUS3D_BACKUP_*``): shown, not changed here."""
    intervals: list[int]
    """The intervals the console offers, in hours."""
    copies: list[BackupCopy]
    """Newest first."""
    last_at: datetime | None
    last_error: str | None


class BackupUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    interval_hours: float = Field(ge=0, le=24 * 30)
    keep: int = Field(ge=1, le=365)
    directory: str | None = Field(default=None, max_length=500)
    """An absolute folder; empty: ``backups/`` next to the database."""


def _service(context: AppContext) -> BackupService:
    if context.backups is None:
        raise HTTPException(409, "Copies need a SQLite database file")
    return context.backups


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _status(context: AppContext) -> BackupStatus:
    service = context.backups
    if service is None:
        return BackupStatus(
            available=False,
            database=None,
            database_bytes=0,
            directory=None,
            interval_hours=0,
            keep=0,
            pinned=context.pinned.backup,
            intervals=list(BACKUP_INTERVALS),
            copies=[],
            last_at=None,
            last_error=None,
        )
    try:
        found = copies(service.directory)
    except OSError:
        found = []  # a folder that cannot be listed (yet); the copy says why
    return BackupStatus(
        available=True,
        database=str(service.database),
        database_bytes=sum(_size(Path(f"{service.database}{suffix}")) for suffix in ("", "-wal")),
        directory=str(service.directory),
        interval_hours=service.interval_hours,
        keep=service.keep,
        pinned=context.pinned.backup,
        intervals=list(BACKUP_INTERVALS),
        copies=[BackupCopy(name=p.name, at=at, bytes=_size(p)) for at, p in reversed(found)],
        last_at=service.last_at,
        last_error=service.last_error,
    )


def _audit(
    context: AppContext,
    user: CurrentUser,
    detail: str,
    outcome: AuditOutcome = AuditOutcome.SUCCESS,
) -> None:
    with context.session_factory() as session:
        record(
            session,
            at=context.clock.now(),
            actor=user.username,
            action=AuditAction.SETTINGS_CHANGED,
            outcome=outcome,
            detail=detail,
        )
        session.commit()


@router.get("", operation_id="getBackups")
def get_backups(context: ContextDep, _: AdminDep) -> BackupStatus:
    """The database, how it is copied, and the copies."""
    return _status(context)


@router.put("/settings", operation_id="setBackups")
async def set_backups(
    body: BackupUpdate, session: SessionDep, context: ContextDep, user: AdminDep
) -> BackupStatus:
    """How often, how many and where. The folder is created if missing and must be
    writable by Nexus3d."""
    _service(context)
    if context.pinned.backup:
        raise HTTPException(409, "The copies are set by the operator (NEXUS3D_BACKUP_*)")
    try:
        preference = BackupPreference(
            interval_hours=body.interval_hours, keep=body.keep, directory=body.directory
        )
    except ValidationError as exc:
        raise HTTPException(422, first_error(exc)) from None
    if preference.directory is not None:
        try:
            await asyncio.to_thread(usable_directory, Path(preference.directory))
        except BackupError as exc:
            raise HTTPException(422, str(exc)) from None
    session.rollback()

    def change(p: Preferences, _key: str | None) -> Changed:
        return Changed(
            p.model_copy(update={"backup": preference}),
            f"database copies: {every(preference.interval_hours)}, keep {preference.keep}, "
            f"folder {preference.directory or 'next to the database'}",
        )

    await apply_change(context, user, change)
    return await asyncio.to_thread(_status, context)


@router.post("", operation_id="copyDatabase", status_code=status.HTTP_201_CREATED)
async def copy_database(context: ContextDep, user: AdminDep) -> BackupStatus:
    """A copy now, whatever the schedule."""
    service = _service(context)
    try:
        path = await asyncio.to_thread(service.copy_now)
    except Exception:  # recorded by the service (last_error), said in a few words
        reason = service.last_error or "unknown error"
        await asyncio.to_thread(
            _audit, context, user, f"database copy failed: {reason}", AuditOutcome.FAILED
        )
        raise HTTPException(409, f"The copy failed: {reason}") from None
    await asyncio.to_thread(_audit, context, user, f"database copied: {path.name}")
    return await asyncio.to_thread(_status, context)
