"""One's own account: password and sessions (ADR 0020); second factors (ADR 0021)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

from nexus3d.api.context import ContextDep, SessionDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import AccountDep
from nexus3d.api.v1.users import SessionInfo, sessions_of
from nexus3d.audit.log import record
from nexus3d.auth import service
from nexus3d.auth.mfa import has_second_factor
from nexus3d.auth.models import SessionRow, UserRow
from nexus3d.domain import AuditAction, AuditOutcome, Role

router = APIRouter(prefix="/account", tags=["account"], responses=PROBLEM_RESPONSES)

Password = Annotated[str, Field(min_length=1, max_length=service.MAX_PASSWORD_LENGTH * 4)]


class AccountView(BaseModel):
    username: str
    role: Role
    zones: list[str] | None
    """Zones in the account's area, child zones included; None: everything."""
    second_factor: bool
    needs_second_factor: bool
    """An administrator who must set up a second factor before anything else."""


class PasswordChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current: Password
    new: Password


def _row(session: SessionDep, user_id: str) -> UserRow:
    row = session.get(UserRow, uuid.UUID(user_id))
    if row is None:
        raise HTTPException(401, "Not signed in")
    return row


@router.get("", operation_id="getAccount")
def get_account(session: SessionDep, user: AccountDep) -> AccountView:
    row = _row(session, user.id)
    return AccountView(
        username=user.username,
        role=user.role,
        zones=None if user.zones is None else sorted(user.zones),
        second_factor=has_second_factor(session, row),
        needs_second_factor=user.needs_second_factor,
    )


@router.put("/password", operation_id="changePassword", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    body: PasswordChange, session: SessionDep, context: ContextDep, user: AccountDep
) -> None:
    """Needs the current password; ends every other session of the account."""
    key = f"password|{user.id}"
    if (wait := context.throttle.attempt(key)) is not None:
        raise HTTPException(
            429, "Too many attempts; try again later", headers={"Retry-After": str(wait)}
        )
    if service.authenticate(session, user.username, body.current) is None:
        session.commit()
        raise HTTPException(403, "The current password is wrong")
    if problem := service.check_password(body.new, user.username):
        raise HTTPException(422, problem)
    context.throttle.succeeded(key)
    row = _row(session, user.id)
    now = context.clock.now()
    row.password_hash = service.hash_password(body.new)
    row.password_changed_at = now
    ended = service.end_sessions(session, row.id, keep=user.session_id)
    record(
        session,
        at=now,
        actor=user.username,
        action=AuditAction.ACCOUNT_CHANGED,
        outcome=AuditOutcome.SUCCESS,
        detail=f"password changed, {ended} other sessions ended",
    )
    session.commit()


@router.get("/sessions", operation_id="listMySessions")
def list_my_sessions(
    session: SessionDep, context: ContextDep, user: AccountDep
) -> list[SessionInfo]:
    return sessions_of(session, uuid.UUID(user.id), context.clock.now(), user.session_id)


@router.delete(
    "/sessions/{session_id}", operation_id="endMySession", status_code=status.HTTP_204_NO_CONTENT
)
def end_my_session(
    session_id: uuid.UUID, session: SessionDep, context: ContextDep, user: AccountDep
) -> None:
    row = (
        session.query(SessionRow).filter_by(id=session_id, user_id=uuid.UUID(user.id)).one_or_none()
    )
    if row is None:
        raise HTTPException(404, "No such session")
    session.delete(row)
    record(
        session,
        at=context.clock.now(),
        actor=user.username,
        action=AuditAction.ACCOUNT_CHANGED,
        outcome=AuditOutcome.SUCCESS,
        detail="a session ended" + (" (this one)" if session_id == user.session_id else ""),
    )
    session.commit()
