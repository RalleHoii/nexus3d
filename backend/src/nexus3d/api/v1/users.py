"""Accounts, groups and invitations, for administrators (ADR 0020)."""

import threading
import uuid
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from nexus3d.api.context import AppContext, ContextDep, SessionDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import AdminDep, CurrentUser
from nexus3d.audit.log import record
from nexus3d.auth import service
from nexus3d.auth.mfa import has_second_factor, reset_second_factors
from nexus3d.auth.models import (
    GroupRow,
    InvitationRow,
    MembershipRow,
    SessionRow,
    UserRow,
)
from nexus3d.chat.models import ChatMessageRow
from nexus3d.config import DisplayText
from nexus3d.domain import AuditAction, AuditOutcome, Role
from nexus3d.tools.models import EvidenceRow, ToolCallRow

router = APIRouter(tags=["users"], responses={**PROBLEM_RESPONSES, 409: PROBLEM_RESPONSES[404]})

INVITATION_LIFETIME = timedelta(hours=72)
GROUP_NAME = r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,63}$"


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class UserView(BaseModel):
    id: uuid.UUID
    username: str
    role: Role
    disabled: bool
    created_at: datetime
    last_login_at: datetime | None
    group_ids: list[uuid.UUID]
    second_factor: bool
    sessions: int


class UserUpdate(_Body):
    role: Role | None = None
    group_ids: list[uuid.UUID] | None = Field(default=None, max_length=100)
    disabled: bool | None = None


class GroupInput(_Body):
    name: str = Field(pattern=GROUP_NAME)
    all_zones: bool = False
    zones: list[Annotated[DisplayText, Field(min_length=1, max_length=100)]] = Field(
        default_factory=list, max_length=200
    )

    @field_validator("zones")
    @classmethod
    def _unique(cls, zones: list[str]) -> list[str]:
        return list(dict.fromkeys(zones))


class GroupView(BaseModel):
    id: uuid.UUID
    name: str
    all_zones: bool
    zones: list[str]
    members: list[str]


class InvitationInput(_Body):
    role: Role = Role.VIEWER
    group_ids: list[uuid.UUID] = Field(default_factory=list, max_length=100)
    note: DisplayText | None = Field(default=None, max_length=100)
    """For whom it is, e.g. a name; shown in the list of open invitations."""


class InvitationView(BaseModel):
    id: uuid.UUID
    role: Role
    group_ids: list[uuid.UUID]
    note: str | None
    created_by: str
    created_at: datetime
    expires_at: datetime
    used_at: datetime | None
    used_by: str | None


class InvitationCreated(InvitationView):
    token: str
    """Shown once: the link is ``/?invite=<token>``. Only its hash is stored."""


class SessionInfo(BaseModel):
    id: uuid.UUID
    created_at: datetime
    last_seen_at: datetime | None
    expires_at: datetime
    client: str | None
    user_agent: str | None
    current: bool = False


def _audit(
    session: Session, at: datetime, user: CurrentUser, action: AuditAction, detail: str
) -> None:
    record(
        session,
        at=at,
        actor=user.username,
        action=action,
        outcome=AuditOutcome.SUCCESS,
        detail=detail[:1000],
    )


def _groups_of(session: Session) -> dict[uuid.UUID, list[uuid.UUID]]:
    out: dict[uuid.UUID, list[uuid.UUID]] = {}
    for m in session.scalars(select(MembershipRow)):
        out.setdefault(m.user_id, []).append(m.group_id)
    return out


def _user_view(session: Session, user: UserRow, groups: list[uuid.UUID], now: datetime) -> UserView:
    sessions = session.scalar(
        select(func.count())
        .select_from(SessionRow)
        .where(SessionRow.user_id == user.id, SessionRow.expires_at > now, ~SessionRow.pending_mfa)
    )
    return UserView(
        id=user.id,
        username=user.username,
        role=user.role,
        disabled=user.disabled_at is not None,
        created_at=user.created_at,
        last_login_at=user.last_login_at,
        group_ids=sorted(groups),
        second_factor=has_second_factor(session, user),
        sessions=sessions or 0,
    )


def _active_admins(session: Session) -> int:
    return (
        session.scalar(
            select(func.count())
            .select_from(UserRow)
            .where(UserRow.role == Role.ADMIN, UserRow.disabled_at.is_(None))
        )
        or 0
    )


def _user(session: Session, user_id: uuid.UUID) -> UserRow:
    row = session.get(UserRow, user_id)
    if row is None:
        raise HTTPException(404, "No such account")
    return row


def _check_groups(session: Session, ids: list[uuid.UUID]) -> None:
    known = set(session.scalars(select(GroupRow.id).where(GroupRow.id.in_(ids))))
    if missing := [str(i) for i in ids if i not in known]:
        raise HTTPException(422, f"Unknown groups: {', '.join(missing)}")


# --- accounts ---


@router.get("/users", operation_id="listUsers")
def list_users(session: SessionDep, context: ContextDep, user: AdminDep) -> list[UserView]:
    groups = _groups_of(session)
    now = context.clock.now()
    rows = session.scalars(select(UserRow).order_by(func.lower(UserRow.username)))
    return [_user_view(session, r, groups.get(r.id, []), now) for r in rows]


ACCOUNTS = threading.Lock()
"""Changes to roles, disabling and deleting run one at a time, so two of them cannot
both see another active administrator and leave none."""


@router.put("/users/{user_id}", operation_id="updateUser")
def update_user(
    user_id: uuid.UUID, body: UserUpdate, session: SessionDep, context: ContextDep, user: AdminDep
) -> UserView:
    """Role, groups, disabled. The last active administrator keeps the role; disabling
    ends the account's sessions at once."""
    with ACCOUNTS:
        return _update_user(user_id, body, session, context, user)


def _update_user(
    user_id: uuid.UUID, body: UserUpdate, session: Session, context: AppContext, user: CurrentUser
) -> UserView:
    session.expire_all()  # read what the change before this one committed
    row = _user(session, user_id)
    now = context.clock.now()
    changes: list[str] = []
    stays_admin = (body.role or row.role) is Role.ADMIN and not (
        body.disabled if body.disabled is not None else row.disabled_at is not None
    )
    leaves = row.role is Role.ADMIN and row.disabled_at is None and not stays_admin
    if leaves and _active_admins(session) <= 1:
        raise HTTPException(409, "The last active administrator must stay one")
    if body.role is not None and body.role is not row.role:
        changes.append(f"role {row.role.value} → {body.role.value}")
        row.role = body.role
    if body.group_ids is not None:
        _check_groups(session, body.group_ids)
        current = {
            m.group_id
            for m in session.scalars(select(MembershipRow).where(MembershipRow.user_id == row.id))
        }
        wanted = set(body.group_ids)
        if current != wanted:
            for m in session.scalars(select(MembershipRow).where(MembershipRow.user_id == row.id)):
                if m.group_id not in wanted:
                    session.delete(m)
            for gid in wanted - current:
                session.add(MembershipRow(user_id=row.id, group_id=gid))
            names = session.scalars(select(GroupRow.name).where(GroupRow.id.in_(wanted)))
            changes.append("groups: " + (", ".join(sorted(names)) or "none"))
    if body.disabled is not None and body.disabled != (row.disabled_at is not None):
        if body.disabled:
            row.disabled_at = now
            service.end_sessions(session, row.id)
            changes.append("disabled")
        else:
            row.disabled_at = None
            changes.append("enabled")
    if changes:
        _audit(
            session, now, user, AuditAction.ACCOUNT_CHANGED, f"{row.username}: {'; '.join(changes)}"
        )
    session.flush()
    view = _user_view(
        session,
        row,
        [
            m.group_id
            for m in session.scalars(select(MembershipRow).where(MembershipRow.user_id == row.id))
        ],
        now,
    )
    session.commit()
    return view


@router.delete(
    "/users/{user_id}", operation_id="deleteUser", status_code=status.HTTP_204_NO_CONTENT
)
def delete_user(
    user_id: uuid.UUID, session: SessionDep, context: ContextDep, user: AdminDep
) -> None:
    with ACCOUNTS:
        _delete_user(user_id, session, context, user)


def _delete_user(
    user_id: uuid.UUID, session: Session, context: AppContext, user: CurrentUser
) -> None:
    session.expire_all()
    row = _user(session, user_id)
    if str(row.id) == user.id:
        raise HTTPException(409, "You cannot delete your own account; another administrator can")
    if row.role is Role.ADMIN and row.disabled_at is None and _active_admins(session) <= 1:
        raise HTTPException(409, "The last active administrator must stay one")
    _audit(
        session, context.clock.now(), user, AuditAction.ACCOUNT_CHANGED, f"{row.username}: deleted"
    )
    # Tool calls and evidence of the account's chat answers have no foreign key.
    answers = select(ChatMessageRow.id).where(ChatMessageRow.user_id == row.id)
    session.execute(delete(EvidenceRow).where(EvidenceRow.run_id.in_(answers)))
    session.execute(delete(ToolCallRow).where(ToolCallRow.run_id.in_(answers)))
    session.delete(row)
    session.commit()


@router.get("/users/{user_id}/sessions", operation_id="listUserSessions")
def list_user_sessions(
    user_id: uuid.UUID, session: SessionDep, context: ContextDep, user: AdminDep
) -> list[SessionInfo]:
    _user(session, user_id)
    return sessions_of(session, user_id, context.clock.now(), user.session_id)


@router.delete(
    "/users/{user_id}/sessions",
    operation_id="endUserSessions",
    status_code=status.HTTP_204_NO_CONTENT,
)
def end_user_sessions(
    user_id: uuid.UUID, session: SessionDep, context: ContextDep, user: AdminDep
) -> None:
    row = _user(session, user_id)
    ended = service.end_sessions(session, row.id)
    _audit(
        session,
        context.clock.now(),
        user,
        AuditAction.ACCOUNT_CHANGED,
        f"{row.username}: {ended} sessions ended",
    )
    session.commit()


@router.delete(
    "/users/{user_id}/second-factors",
    operation_id="resetSecondFactors",
    status_code=status.HTTP_204_NO_CONTENT,
)
def reset_user_factors(
    user_id: uuid.UUID, session: SessionDep, context: ContextDep, user: AdminDep
) -> None:
    """After a lost phone: TOTP, recovery codes and passkeys of the account removed; its
    sessions end (ADR 0021)."""
    row = _user(session, user_id)
    reset_second_factors(session, row)
    service.end_sessions(session, row.id)
    _audit(
        session,
        context.clock.now(),
        user,
        AuditAction.SECOND_FACTOR,
        f"{row.username}: second factors reset",
    )
    session.commit()


def sessions_of(
    session: Session, user_id: uuid.UUID, now: datetime, current: uuid.UUID | None
) -> list[SessionInfo]:
    rows = session.scalars(
        select(SessionRow)
        .where(SessionRow.user_id == user_id, SessionRow.expires_at > now, ~SessionRow.pending_mfa)
        .order_by(SessionRow.created_at.desc())
    )
    return [
        SessionInfo(
            id=r.id,
            created_at=r.created_at,
            last_seen_at=r.last_seen_at,
            expires_at=r.expires_at,
            client=r.client,
            user_agent=r.user_agent,
            current=r.id == current,
        )
        for r in rows
    ]


# --- groups ---


def _group_view(session: Session, row: GroupRow) -> GroupView:
    members = session.scalars(
        select(UserRow.username)
        .join(MembershipRow, MembershipRow.user_id == UserRow.id)
        .where(MembershipRow.group_id == row.id)
        .order_by(UserRow.username)
    )
    return GroupView(
        id=row.id,
        name=row.name,
        all_zones=row.all_zones,
        zones=list(row.zones),
        members=list(members),
    )


def _group_detail(body: GroupInput) -> str:
    return f"{body.name}: " + (
        "all zones" if body.all_zones else ", ".join(body.zones) or "no zones"
    )


@router.get("/groups", operation_id="listGroups")
def list_groups(session: SessionDep, user: AdminDep) -> list[GroupView]:
    rows = session.scalars(select(GroupRow).order_by(func.lower(GroupRow.name)))
    return [_group_view(session, r) for r in rows]


@router.post("/groups", operation_id="addGroup", status_code=status.HTTP_201_CREATED)
def add_group(
    body: GroupInput, session: SessionDep, context: ContextDep, user: AdminDep
) -> GroupView:
    if session.scalar(select(GroupRow).where(func.lower(GroupRow.name) == body.name.lower())):
        raise HTTPException(409, f"Group {body.name!r} exists already")
    now = context.clock.now()
    row = GroupRow(name=body.name, all_zones=body.all_zones, zones=body.zones, created_at=now)
    session.add(row)
    _audit(session, now, user, AuditAction.GROUP_CHANGED, f"added {_group_detail(body)}")
    session.flush()
    view = _group_view(session, row)
    session.commit()
    return view


@router.put("/groups/{group_id}", operation_id="updateGroup")
def update_group(
    group_id: uuid.UUID, body: GroupInput, session: SessionDep, context: ContextDep, user: AdminDep
) -> GroupView:
    row = session.get(GroupRow, group_id)
    if row is None:
        raise HTTPException(404, "No such group")
    clash = session.scalar(
        select(GroupRow).where(
            func.lower(GroupRow.name) == body.name.lower(), GroupRow.id != group_id
        )
    )
    if clash is not None:
        raise HTTPException(409, f"Group {body.name!r} exists already")
    row.name, row.all_zones, row.zones = body.name, body.all_zones, body.zones
    _audit(
        session,
        context.clock.now(),
        user,
        AuditAction.GROUP_CHANGED,
        f"changed {_group_detail(body)}",
    )
    session.flush()
    view = _group_view(session, row)
    session.commit()
    return view


@router.delete(
    "/groups/{group_id}", operation_id="deleteGroup", status_code=status.HTTP_204_NO_CONTENT
)
def delete_group(
    group_id: uuid.UUID, session: SessionDep, context: ContextDep, user: AdminDep
) -> None:
    row = session.get(GroupRow, group_id)
    if row is None:
        raise HTTPException(404, "No such group")
    _audit(session, context.clock.now(), user, AuditAction.GROUP_CHANGED, f"deleted {row.name}")
    session.delete(row)
    session.commit()


# --- invitations ---


def _invitation_view(row: InvitationRow) -> InvitationView:
    return InvitationView(
        id=row.id,
        role=row.role,
        group_ids=[uuid.UUID(g) for g in row.group_ids],
        note=row.note,
        created_by=row.created_by,
        created_at=row.created_at,
        expires_at=row.expires_at,
        used_at=row.used_at,
        used_by=row.used_by,
    )


@router.get("/invitations", operation_id="listInvitations")
def list_invitations(
    session: SessionDep, context: ContextDep, user: AdminDep
) -> list[InvitationView]:
    """Open invitations (not used, not expired), newest first."""
    rows = session.scalars(
        select(InvitationRow)
        .where(InvitationRow.used_at.is_(None), InvitationRow.expires_at > context.clock.now())
        .order_by(InvitationRow.created_at.desc())
    )
    return [_invitation_view(r) for r in rows]


@router.post("/invitations", operation_id="createInvitation", status_code=status.HTTP_201_CREATED)
def create_invitation(
    body: InvitationInput, session: SessionDep, context: ContextDep, user: AdminDep
) -> InvitationCreated:
    """A one-time link (72 hours). The token is returned once and stored only hashed."""
    _check_groups(session, body.group_ids)
    now = context.clock.now()
    token, digest = service.new_token()
    row = InvitationRow(
        token_hash=digest,
        role=body.role,
        group_ids=[str(g) for g in body.group_ids],
        note=body.note,
        created_by=user.username,
        created_at=now,
        expires_at=now + INVITATION_LIFETIME,
    )
    session.add(row)
    _audit(
        session,
        now,
        user,
        AuditAction.ACCOUNT_CHANGED,
        f"invitation as {body.role.value}" + (f" for {body.note}" if body.note else ""),
    )
    session.flush()
    created = InvitationCreated(**_invitation_view(row).model_dump(), token=token)
    session.commit()
    return created


@router.delete(
    "/invitations/{invitation_id}",
    operation_id="revokeInvitation",
    status_code=status.HTTP_204_NO_CONTENT,
)
def revoke_invitation(
    invitation_id: uuid.UUID, session: SessionDep, context: ContextDep, user: AdminDep
) -> None:
    row = session.get(InvitationRow, invitation_id)
    if row is None or row.used_at is not None:
        raise HTTPException(404, "No open invitation")
    _audit(
        session,
        context.clock.now(),
        user,
        AuditAction.ACCOUNT_CHANGED,
        "invitation revoked" + (f" for {row.note}" if row.note else ""),
    )
    session.delete(row)
    session.commit()
