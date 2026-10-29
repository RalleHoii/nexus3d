"""Authentication, roles and scope for the HTTP API (ADR 0010, ADR 0020, ADR 0021)."""

import re
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus3d.api.context import AppContext, ContextDep, SessionDep
from nexus3d.auth import passkeys
from nexus3d.auth.mfa import has_second_factor
from nexus3d.auth.models import GroupRow, MembershipRow, SessionRow, UserRow
from nexus3d.auth.service import USERNAME_PATTERN, resolve_session, tokens_match
from nexus3d.domain import Role
from nexus3d.preferences import store

SESSION_COOKIE = "nexus3d_session"
CSRF_HEADER = "X-CSRF-Token"
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
LAST_SEEN_STEP = timedelta(minutes=1)
"""How often a session's last use is written (not on every request)."""


@dataclass(frozen=True, slots=True)
class CurrentUser:
    id: str
    username: str
    role: Role = Role.ADMIN
    zones: frozenset[str] | None = None
    """Zones in scope, child zones included; None: everything (ADR 0020)."""
    session_id: uuid.UUID | None = None
    needs_second_factor: bool = False
    """An admin who must set up a second factor first (ADR 0021)."""

    @property
    def everything(self) -> bool:
        return self.zones is None

    def sees_zone(self, zone: str | None) -> bool:
        return self.zones is None or (zone is not None and zone in self.zones)

    def allows(self, role: Role) -> bool:
        return self.role.includes(role)


def check_origin(request: Request) -> None:
    """Refuse cross-site state changes: if the browser sends an Origin, it must be ours
    (same host) or explicitly allowed (``NEXUS3D_ALLOWED_ORIGINS``)."""
    if request.method in _SAFE_METHODS:
        return
    origin = request.headers.get("origin")
    if origin is None:
        return
    if urlsplit(origin).netloc == request.headers.get("host", ""):
        return
    allowed: frozenset[str] = request.app.state.context.allowed_origins
    if origin.rstrip("/") not in allowed:
        raise HTTPException(403, "Cross-origin request refused")


def expand_zones(zones: set[str], parents: dict[str, str | None]) -> frozenset[str]:
    """``zones`` and every zone nested in them (ADR 0017 parents)."""
    out = set(zones)
    grew = True
    while grew:
        grew = False
        for child, parent in parents.items():
            if parent in out and child not in out:
                out.add(child)
                grew = True
    return frozenset(out)


def scope_of(session: Session, user: UserRow) -> frozenset[str] | None:
    """The zones a user sees: everything for admins and for a group with all zones,
    otherwise the union of its groups' zones with their child zones; nothing without
    a group."""
    if user.role is Role.ADMIN:
        return None
    groups = list(
        session.scalars(
            select(GroupRow)
            .join(MembershipRow, MembershipRow.group_id == GroupRow.id)
            .where(MembershipRow.user_id == user.id)
        )
    )
    if any(g.all_zones for g in groups):
        return None
    named = {z for g in groups for z in g.zones}
    parents = {z.name: z.parent for z in store.load(session).zones} if named else {}
    return expand_zones(named, parents)


def second_factor_enforced(context: AppContext, session: Session, user: UserRow) -> bool:
    """The installation requires a second factor of this account (administrators)."""
    if user.role is not Role.ADMIN:
        return False
    return context.pinned.require_2fa or store.load(session).require_2fa_admins


def second_factor_required(context: AppContext, session: Session, user: UserRow) -> bool:
    """An admin without a second factor where the installation requires one."""
    return second_factor_enforced(context, session, user) and not has_second_factor(session, user)


PROXY_SECRET_HEADER = "X-Nexus3d-Proxy-Secret"  # noqa: S105 (a header name)
_USERNAME = re.compile(USERNAME_PATTERN)


def proxied_name(request: Request, context: AppContext) -> str | None:
    """Who a sign-in portal says the request is from (forward auth, ADR 0033): the
    name, "" when the portal names nobody, None when the request does not carry the
    proxy's secret (then no header of it counts)."""
    if context.forward_auth is None:
        return None
    header, secret = context.forward_auth
    sent = request.headers.getlist(PROXY_SECRET_HEADER)
    if len(sent) != 1 or not tokens_match(sent[0], secret.get_secret_value()):
        return None
    # Exactly one value: a proxy that appends its header to one the browser sent must
    # not let the browser's count (nor a comma-joined list).
    names = request.headers.getlist(header)
    name = names[0].strip() if len(names) == 1 else ""
    return name if _USERNAME.fullmatch(name) else ""


def _resolve(
    request: Request, session: Session, context: AppContext, *, pending: bool = False
) -> tuple[UserRow, SessionRow]:
    token = request.cookies.get(SESSION_COOKIE)
    now = context.clock.now()
    resolved = resolve_session(session, token, now) if token else None
    if resolved is None:
        raise HTTPException(401, "Not signed in", headers={"WWW-Authenticate": "Cookie"})
    user, row = resolved
    if user.disabled_at is not None or (row.pending_mfa and not pending):
        raise HTTPException(401, "Not signed in", headers={"WWW-Authenticate": "Cookie"})
    if context.forward_auth is not None:
        # The portal stays in charge: its sessions hold only while it names their user,
        # and it can end any session by naming someone else.
        name = proxied_name(request, context)
        if (row.via_proxy and name != user.username) or (name and name != user.username):
            raise HTTPException(401, "Not signed in", headers={"WWW-Authenticate": "Cookie"})
    if request.method not in _SAFE_METHODS:
        check_origin(request)
        sent = request.headers.get(CSRF_HEADER, "")
        if not sent or not tokens_match(sent, row.csrf_token):
            raise HTTPException(403, "Missing or invalid CSRF token")
    return user, row


def _current(
    request: Request, session: Session, context: AppContext, *, setup_only: bool
) -> CurrentUser:
    user, row = _resolve(request, session, context)
    now = context.clock.now()
    # Through a portal, its own sign-in and second factor count instead (ADR 0033).
    needs = not row.via_proxy and second_factor_required(context, session, user)
    if needs and not setup_only:
        raise HTTPException(403, "Set up a second factor first (required for administrators)")
    current = CurrentUser(
        id=str(user.id),
        username=user.username,
        role=user.role,
        zones=scope_of(session, user),
        session_id=row.id,
        needs_second_factor=needs,
    )
    if row.last_seen_at is None or now - row.last_seen_at >= LAST_SEEN_STEP:
        row.last_seen_at = now
        session.commit()
    else:
        # End the read: the connection goes back to the pool instead of being held while
        # the request waits, e.g. for the settings lock.
        session.rollback()
    return current


def refreshed(session: Session, user: CurrentUser) -> CurrentUser | None:
    """The account as it is now (role, area), for work that outlives its request; None
    if it is gone or disabled."""
    row = session.get(UserRow, uuid.UUID(user.id))
    if row is None or row.disabled_at is not None:
        return None
    return CurrentUser(
        id=user.id,
        username=row.username,
        role=row.role,
        zones=scope_of(session, row),
        session_id=user.session_id,
    )


def require_user(request: Request, session: SessionDep, context: ContextDep) -> CurrentUser:
    return _current(request, session, context, setup_only=False)


def require_account(request: Request, session: SessionDep, context: ContextDep) -> CurrentUser:
    """Signed in, also while a required second factor is still to be set up: for the
    routes of one's own account."""
    return _current(request, session, context, setup_only=True)


def require_pending(
    request: Request, session: SessionDep, context: ContextDep
) -> tuple[UserRow, SessionRow]:
    """A session that may still be waiting for its second factor (finishing sign-in,
    signing out)."""
    return _resolve(request, session, context, pending=True)


def require_operator(user: Annotated[CurrentUser, Depends(require_user)]) -> CurrentUser:
    if not user.allows(Role.OPERATOR):
        raise HTTPException(403, "Operators and administrators only")
    return user


def require_admin(user: Annotated[CurrentUser, Depends(require_user)]) -> CurrentUser:
    if not user.allows(Role.ADMIN):
        raise HTTPException(403, "Administrators only")
    return user


UserDep = Annotated[CurrentUser, Depends(require_user)]
AccountDep = Annotated[CurrentUser, Depends(require_account)]
OperatorDep = Annotated[CurrentUser, Depends(require_operator)]
AdminDep = Annotated[CurrentUser, Depends(require_admin)]


def relying_party(request: Request, context: AppContext) -> passkeys.RelyingParty:
    """Passkeys belong to the host the console is served from. With a configured
    relying party (a domain, ``NEXUS3D_WEBAUTHN_RP_ID``), only ``https://<that
    domain>`` and ``NEXUS3D_ALLOWED_ORIGINS`` count: a domain-wide passkey must not be
    accepted from any page of the domain that reaches the server with its own Host."""
    if context.webauthn_rp_id:
        rp_id = context.webauthn_rp_id
        origins = {f"https://{rp_id}"} | set(context.allowed_origins)
        return passkeys.RelyingParty(rp_id=rp_id, origins=tuple(sorted(origins)))
    host = request.headers.get("host", "")
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    scheme = (
        "https" if request.url.scheme == "https" or forwarded == "https" else request.url.scheme
    )
    origin = request.headers.get("origin") or f"{scheme}://{host}"
    # The relying party is then this very host, so a passkey answers only for it.
    return passkeys.RelyingParty(rp_id=urlsplit(origin).hostname or "", origins=(origin,))
