import asyncio
import logging
import uuid
from datetime import datetime
from typing import Annotated, Any, cast, get_args

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from nexus3d.api.context import AppContext, ContextDep, SessionDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import (
    SESSION_COOKIE,
    check_origin,
    proxied_name,
    relying_party,
    require_pending,
    second_factor_required,
)
from nexus3d.audit.log import record
from nexus3d.auth import mfa, passkeys, service
from nexus3d.auth.mfa import has_second_factor
from nexus3d.auth.models import (
    GroupRow,
    InvitationRow,
    MembershipRow,
    PasskeyRow,
    SessionRow,
    UserRow,
)
from nexus3d.auth.oidc import FLOW_SECONDS, Identity, OidcError
from nexus3d.config import Theme
from nexus3d.domain import AuditAction, AuditOutcome, Role
from nexus3d.push.models import PushSubscriptionRow

THEMES = get_args(Theme)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"], responses=PROBLEM_RESPONSES)

Username = Annotated[str, Field(pattern=service.USERNAME_PATTERN)]
Password = Annotated[str, Field(min_length=1, max_length=1024)]


class SessionView(BaseModel):
    authenticated: bool
    username: str | None = None
    role: Role | None = None
    pending_second_factor: bool = Field(
        default=False, description="Password checked; finish with /auth/mfa (ADR 0021)."
    )
    needs_second_factor: bool = Field(
        default=False, description="An administrator who must set up a second factor first."
    )
    csrf_token: str | None = Field(
        default=None, description="Send as X-CSRF-Token header on state-changing requests."
    )
    setup_required: bool = Field(description="No account exists yet; use /auth/setup.")
    via_portal: bool = Field(
        default=False, description="Signed in through the sign-in portal (ADR 0033)."
    )
    portal_refused: bool = Field(
        default=False, description="The sign-in portal named no active account here."
    )
    sso_name: str | None = Field(
        default=None, description="Single sign-on is offered: the provider's name (ADR 0033)."
    )
    setup_token_required: bool = Field(
        default=True, description="Setup needs the token from the server log."
    )
    setup_open_seconds: int = Field(
        default=0, description="Seconds left to create the first account without a token."
    )
    theme: Theme | None = Field(
        default=None, description="The account's own theme (ADR 0018); none: the installation's."
    )


class LoginRequest(BaseModel):
    username: Username
    password: Password


class SetupRequest(BaseModel):
    token: str | None = Field(
        default=None,
        min_length=1,
        max_length=256,
        description="Setup token from the server log; not needed while setup is open.",
    )
    username: Username
    password: Annotated[str, Field(min_length=service.MIN_PASSWORD_LENGTH, max_length=1024)]


def _https(request: Request) -> bool:
    """Served over HTTPS, directly or behind a TLS proxy. The forwarded header may be
    forged, but it only ever adds the Secure flag, which cannot weaken the cookie."""
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return request.url.scheme == "https" or forwarded == "https"


def _set_cookie(
    request: Request, response: Response, new: service.NewSession, context: AppContext
) -> None:
    secure = context.cookie_secure or _https(request)
    response.set_cookie(
        SESSION_COOKIE,
        new.token,
        max_age=int(service.SESSION_LIFETIME.total_seconds()),
        httponly=True,
        samesite="strict",
        secure=secure,
        path="/",
    )


def _client(request: Request) -> str:
    return request.client.host if request.client else "unknown"


# Attempts per client address and window, over all usernames (password spraying).
ADDRESS_LIMIT = 20


def _throttled(context: AppContext, *checks: tuple[str, int | None]) -> None:
    for key, limit in checks:
        wait = context.throttle.attempt(key, limit)
        if wait is not None:
            raise HTTPException(
                429, "Too many attempts; try again later", headers={"Retry-After": str(wait)}
            )


@router.get("/session", operation_id="getSession")
def get_session(
    request: Request, response: Response, session: SessionDep, context: ContextDep
) -> SessionView:
    token = request.cookies.get(SESSION_COOKIE)
    now = context.clock.now()
    resolved = service.resolve_session(session, token, now) if token else None
    if resolved is not None and resolved[0].disabled_at is not None:
        resolved = None
    name = proxied_name(request, context)
    if resolved is not None and context.forward_auth is not None:
        user, row = resolved
        if (row.via_proxy and name != user.username) or (name and name != user.username):
            # The portal names someone else, or nobody for its own session: ended.
            service.end_session(session, token or "")
            session.commit()
            resolved = None
    if resolved is None and name:
        return _through_portal(request, response, session, context, name)
    if resolved is None:
        if service.has_users(session):
            return SessionView(authenticated=False, setup_required=False, sso_name=_sso(context))
        open_seconds = context.setup_token.open_seconds()
        return SessionView(
            authenticated=False,
            setup_required=True,
            setup_token_required=open_seconds == 0,
            setup_open_seconds=open_seconds,
        )
    user, row = resolved
    return _signed_in(context, session, user, row)


OIDC_COOKIE = "nexus3d_oidc"
OIDC_PATH = "/api/v1/auth/oidc"


def _sso(context: AppContext) -> str | None:
    return context.oidc_name if context.oidc is not None else None


@router.get("/oidc/start", operation_id="startSingleSignOn", status_code=303)
async def start_single_sign_on(
    request: Request, context: ContextDep, link: bool = False
) -> RedirectResponse:
    """Send the browser to the provider (ADR 0033); 404 when single sign-on is off.
    ``link``: the signed-in account links the identity the provider vouches for (only
    a linked identity ever signs in)."""
    if context.oidc is None:
        raise HTTPException(404, "Single sign-on is not set up")
    linking: str | None = None
    if link:
        linking = await asyncio.to_thread(_signed_in_account, request, context)
        if linking is None:
            raise HTTPException(401, "Sign in first to link single sign-on")
    try:
        url, cookie = await context.oidc.start(linking)
    except OidcError as exc:
        log.warning("single sign-on could not start: %s", exc.code)
        return RedirectResponse(f"/?sso={exc.code}", status_code=303)
    response = RedirectResponse(url, status_code=303)
    # Lax: the provider sends the browser back with a top-level GET from its own site.
    response.set_cookie(
        OIDC_COOKIE,
        cookie,
        max_age=FLOW_SECONDS,
        httponly=True,
        samesite="lax",
        secure=context.cookie_secure or _https(request),
        path=OIDC_PATH,
    )
    return response


def _signed_in_account(request: Request, context: AppContext) -> str | None:
    """The id of the account signed in with a full session in this browser, or None."""
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    with context.session_factory() as session:
        resolved = service.resolve_session(session, token, context.clock.now())
        if resolved is None:
            return None
        user, row = resolved
        if user.disabled_at is not None or row.pending_mfa:
            return None
        return str(user.id)


@router.get("/oidc/callback", operation_id="finishSingleSignOn", status_code=303)
async def finish_single_sign_on(
    request: Request,
    context: ContextDep,
    state: Annotated[str, Query(max_length=200)] = "",
    code: Annotated[str, Query(max_length=2048)] = "",
    error: Annotated[str | None, Query(max_length=200)] = None,
) -> RedirectResponse:
    """Where the provider sends the browser back: check everything, then link the
    identity to the account that asked, or sign in the account it is linked to (with
    Nexus3d's second factor if it has one). Failures go back with a short reason."""
    if context.oidc is None:
        raise HTTPException(404, "Single sign-on is not set up")
    oidc = context.oidc

    def back(reason: str) -> RedirectResponse:
        response = RedirectResponse(f"/?sso={reason}", status_code=303)
        response.delete_cookie(OIDC_COOKIE, path=OIDC_PATH)
        return response

    try:
        # Only a flow this browser started (a sealed cookie) is worth an audit entry:
        # anyone can call this address.
        flow = oidc.flow(state=state, cookie=request.cookies.get(OIDC_COOKIE))
    except OidcError as exc:
        return back(exc.code)
    try:
        if error is not None:
            raise OidcError("provider_refused")
        identity = await oidc.finish(flow, code)
    except OidcError as exc:
        await asyncio.to_thread(_sso_denied, context, exc.code)
        return back(exc.code)
    if flow.link is not None:
        outcome = await asyncio.to_thread(_sso_link, context, flow.link, identity)
        return back(outcome)
    new = await asyncio.to_thread(_sso_session, request, context, identity)
    if new is None:
        return back("not_linked")
    response = RedirectResponse("/", status_code=303)
    response.delete_cookie(OIDC_COOKIE, path=OIDC_PATH)
    _set_cookie(request, response, new, context)
    return response


def _sso_denied(context: AppContext, why: str) -> None:
    with context.session_factory() as session, session.begin():
        record(
            session,
            at=context.clock.now(),
            actor="single sign-on",
            action=AuditAction.LOGIN,
            outcome=AuditOutcome.DENIED,
            detail=f"single sign-on failed ({why})",
        )


def _sso_link(context: AppContext, user_id: str, identity: Identity) -> str:
    """Link the identity to the account that started the flow: "linked", or why not."""
    now = context.clock.now()
    with context.session_factory() as session, session.begin():
        user = session.get(UserRow, uuid.UUID(user_id))
        if user is None or user.disabled_at is not None:
            return "not_linked"
        taken = session.scalar(
            select(UserRow).where(
                UserRow.oidc_issuer == identity.issuer,
                UserRow.oidc_subject == identity.subject,
                UserRow.id != user.id,
            )
        )
        if taken is not None:
            record(
                session,
                at=now,
                actor=user.username,
                action=AuditAction.ACCOUNT_CHANGED,
                outcome=AuditOutcome.DENIED,
                detail="single sign-on not linked: the identity belongs to another account",
            )
            return "linked_elsewhere"
        user.oidc_issuer, user.oidc_subject = identity.issuer, identity.subject
        record(session, at=now, actor=user.username, action=AuditAction.ACCOUNT_CHANGED,
               outcome=AuditOutcome.SUCCESS, detail="single sign-on linked")  # fmt: skip
        return "linked"


def _sso_session(
    request: Request, context: AppContext, identity: Identity
) -> service.NewSession | None:
    """A session for the active account this identity is linked to; pending its second
    factor when it has one (the provider's sign-in replaces the password only)."""
    now = context.clock.now()
    with context.session_factory() as session, session.begin():
        user = session.scalar(
            select(UserRow).where(
                UserRow.oidc_issuer == identity.issuer, UserRow.oidc_subject == identity.subject
            )
        )
        if user is None or user.disabled_at is not None:
            record(
                session,
                at=now,
                actor="single sign-on",
                action=AuditAction.LOGIN,
                outcome=AuditOutcome.DENIED,
                detail="the identity is linked to no active account",
            )
            return None
        pending = has_second_factor(session, user)
        new = service.start_session(
            session,
            user,
            now,
            client=_client(request),
            user_agent=_user_agent(request),
            pending_mfa=pending,
        )
        record(
            session,
            at=now,
            actor=user.username,
            action=AuditAction.LOGIN,
            outcome=AuditOutcome.SUCCESS,
            detail=f"through single sign-on, from {_client(request)}"
            + (", second factor due" if pending else ""),
        )
        return new


def _through_portal(
    request: Request, response: Response, session: Session, context: AppContext, name: str
) -> SessionView:
    """A session from a sign-in portal's word (forward auth, ADR 0033): only for an
    existing, active account; the portal's sign-in counts instead of Nexus3d's."""
    now = context.clock.now()
    user = session.scalar(select(UserRow).where(UserRow.username == name))
    if user is None or user.disabled_at is not None:
        record(
            session,
            at=now,
            actor="sign-in portal",
            action=AuditAction.LOGIN,
            outcome=AuditOutcome.DENIED,
            detail="the portal named no active account",
        )
        session.commit()
        return SessionView(
            authenticated=False, setup_required=False, portal_refused=True, sso_name=_sso(context)
        )
    new = service.start_session(
        session, user, now, client=_client(request), user_agent=_user_agent(request), via_proxy=True
    )
    record(
        session,
        at=now,
        actor=user.username,
        action=AuditAction.LOGIN,
        outcome=AuditOutcome.SUCCESS,
        detail=f"through the sign-in portal, from {_client(request)}",
    )
    session.commit()
    _set_cookie(request, response, new, context)
    row = session.get(SessionRow, service.digest(new.token))
    if row is None:  # just written
        raise HTTPException(500, "Session not stored")
    return _signed_in(context, session, user, row)


def _signed_in(
    context: AppContext, session: Session, user: UserRow, row: SessionRow
) -> SessionView:
    if row.pending_mfa:
        return SessionView(
            authenticated=False,
            username=user.username,
            csrf_token=row.csrf_token,
            setup_required=False,
            pending_second_factor=True,
        )
    return SessionView(
        authenticated=True,
        username=user.username,
        role=user.role,
        csrf_token=row.csrf_token,
        setup_required=False,
        needs_second_factor=not row.via_proxy and second_factor_required(context, session, user),
        via_portal=row.via_proxy,
        theme=cast(Theme, user.theme) if user.theme in THEMES else None,
    )


def _user_agent(request: Request) -> str | None:
    return request.headers.get("user-agent")


@router.post("/setup", operation_id="completeSetup")
def complete_setup(
    body: SetupRequest,
    request: Request,
    response: Response,
    session: SessionDep,
    context: ContextDep,
) -> SessionView:
    """Create the first account: with the one-time setup token from the server log, or
    without it shortly after the first start (``setup_open_seconds``)."""
    check_origin(request)
    now = context.clock.now()
    if service.has_users(session):
        # Not an attempt on anything: nothing to audit, so this cannot flood the log.
        raise HTTPException(403, "Setup is not available or the token is wrong")
    _throttled(context, (f"setup|{_client(request)}", None))
    claimed = context.setup_token.value
    if not context.setup_token.consume(body.token):
        record(
            session,
            at=now,
            actor=body.username,
            action=AuditAction.SETUP_COMPLETED,
            outcome=AuditOutcome.DENIED,
            detail=f"from {_client(request)}",
        )
        session.commit()
        raise HTTPException(403, "Setup is not available or the token is wrong")
    try:
        user = service.create_user(session, body.username, body.password, now)
        new = service.start_session(
            session, user, now, client=_client(request), user_agent=_user_agent(request)
        )
        record(
            session,
            at=now,
            actor=user.username,
            action=AuditAction.SETUP_COMPLETED,
            outcome=AuditOutcome.SUCCESS,
            detail=f"from {_client(request)}, "
            + ("with the setup token" if body.token else "in the open setup window"),
        )
        session.commit()
    except Exception:
        session.rollback()
        if claimed is not None:
            context.setup_token.restore(claimed)  # so setup stays possible
        raise
    _set_cookie(request, response, new, context)
    return SessionView(
        authenticated=True,
        username=user.username,
        role=user.role,
        csrf_token=new.csrf_token,
        setup_required=False,
    )


@router.post("/login", operation_id="login")
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    session: SessionDep,
    context: ContextDep,
) -> SessionView:
    check_origin(request)
    now = context.clock.now()
    key = f"login|{body.username.lower()}|{_client(request)}"
    _throttled(context, (key, None), (f"address|{_client(request)}", ADDRESS_LIMIT))
    user = service.authenticate(session, body.username, body.password)
    if user is None:
        record(
            session,
            at=now,
            actor=body.username,
            action=AuditAction.LOGIN,
            outcome=AuditOutcome.DENIED,
            detail=f"from {_client(request)}",
        )
        session.commit()
        raise HTTPException(401, "Wrong username or password")
    context.throttle.succeeded(key)
    pending = has_second_factor(session, user)
    new = service.start_session(
        session,
        user,
        now,
        client=_client(request),
        user_agent=_user_agent(request),
        pending_mfa=pending,
    )
    record(
        session,
        at=now,
        actor=user.username,
        action=AuditAction.LOGIN,
        outcome=AuditOutcome.SUCCESS,
        detail=f"from {_client(request)}" + (", second factor due" if pending else ""),
    )
    session.commit()
    _set_cookie(request, response, new, context)
    row = session.get(SessionRow, service.digest(new.token))
    if row is None:  # just written
        raise HTTPException(500, "Session not stored")
    return _signed_in(context, session, user, row)


@router.post("/logout", operation_id="logout")
def logout(
    request: Request,
    response: Response,
    session: SessionDep,
    context: ContextDep,
    signed_in: Annotated[tuple[UserRow, SessionRow], Depends(require_pending)],
) -> SessionView:
    """Also from a sign-in still waiting for its second factor."""
    user, row = signed_in
    # This browser's push subscription goes with the sign-in (ADR 0034): the next
    # person on a shared browser does not receive this one's incidents.
    session.execute(delete(PushSubscriptionRow).where(PushSubscriptionRow.session_id == row.id))
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        service.end_session(session, token)
    record(
        session,
        at=context.clock.now(),
        actor=user.username,
        action=AuditAction.LOGOUT,
        outcome=AuditOutcome.SUCCESS,
    )
    session.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")
    return SessionView(authenticated=False, setup_required=False)


# --- second factor (ADR 0021) ---

Pending = Annotated[tuple[UserRow, SessionRow], Depends(require_pending)]


class SecondFactorRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str | None = Field(default=None, min_length=6, max_length=10)
    """From the authenticator app."""
    recovery_code: str | None = Field(default=None, min_length=8, max_length=32)
    """One of the recovery codes; each works once."""


class PasskeyAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    credential: dict[str, Any]
    """What ``navigator.credentials.get`` returned, as JSON."""


def _waiting(signed_in: tuple[UserRow, SessionRow]) -> tuple[UserRow, SessionRow]:
    user, row = signed_in
    if not row.pending_mfa:
        raise HTTPException(409, "This sign-in is complete already")
    return user, row


def _second_factor_done(
    request: Request,
    response: Response,
    session: Session,
    context: AppContext,
    user: UserRow,
    row: SessionRow,
    how: str,
) -> SessionView:
    now = context.clock.now()
    context.throttle.succeeded(f"mfa|{user.id}")
    new = service.complete_session(session, row, user, now)
    record(
        session,
        at=now,
        actor=user.username,
        action=AuditAction.SECOND_FACTOR,
        outcome=AuditOutcome.SUCCESS,
        detail=f"signed in with {how} from {_client(request)}",
    )
    session.commit()
    _set_cookie(request, response, new, context)
    full = session.get(SessionRow, service.digest(new.token))
    if full is None:  # just written
        raise HTTPException(500, "Session not stored")
    return _signed_in(context, session, user, full)


def _second_factor_failed(
    request: Request, session: Session, context: AppContext, user: UserRow, how: str
) -> None:
    record(
        session,
        at=context.clock.now(),
        actor=user.username,
        action=AuditAction.SECOND_FACTOR,
        outcome=AuditOutcome.DENIED,
        detail=f"{how} refused from {_client(request)}",
    )
    session.commit()


@router.post("/mfa", operation_id="completeSecondFactor")
def complete_second_factor(
    body: SecondFactorRequest,
    request: Request,
    response: Response,
    session: SessionDep,
    context: ContextDep,
    signed_in: Pending,
) -> SessionView:
    """Finish a sign-in with a code from the app or a recovery code."""
    user, row = _waiting(signed_in)
    if (body.code is None) == (body.recovery_code is None):
        raise HTTPException(422, "Send either a code or a recovery code")
    _throttled(context, (f"mfa|{user.id}", None))
    now = context.clock.now()
    if body.code is not None:
        how = "a code from the app"
        ok = mfa.check_totp(session, context.vault, user, body.code, now)
    else:
        how = "a recovery code"
        ok = mfa.use_recovery_code(session, user, body.recovery_code or "", now)
    if not ok:
        _second_factor_failed(request, session, context, user, how)
        raise HTTPException(401, "That code does not match")
    return _second_factor_done(request, response, session, context, user, row, how)


def _user_passkeys(session: Session, user: UserRow) -> list[PasskeyRow]:
    return list(session.scalars(select(PasskeyRow).where(PasskeyRow.user_id == user.id)))


@router.post("/mfa/passkey/options", operation_id="passkeySignInOptions")
def passkey_sign_in_options(
    request: Request, session: SessionDep, context: ContextDep, signed_in: Pending
) -> dict[str, Any]:
    """Options for ``navigator.credentials.get``; the challenge stays with this session."""
    user, row = _waiting(signed_in)
    found = _user_passkeys(session, user)
    if not found:
        raise HTTPException(409, "This account has no passkey")
    raw, row.challenge = passkeys.challenge_for(passkeys.AUTHENTICATE)
    options = passkeys.authentication_options(relying_party(request, context), found, raw)
    session.commit()
    return options


@router.post("/mfa/passkey", operation_id="completeSecondFactorWithPasskey")
def complete_with_passkey(
    body: PasskeyAnswer,
    request: Request,
    response: Response,
    session: SessionDep,
    context: ContextDep,
    signed_in: Pending,
) -> SessionView:
    user, row = _waiting(signed_in)
    _throttled(context, (f"mfa|{user.id}", None))
    challenge = passkeys.stored_challenge(row.challenge, passkeys.AUTHENTICATE)
    row.challenge = None  # each challenge is answered once
    passkey = passkeys.find_passkey(_user_passkeys(session, user), body.credential)
    if challenge is None or passkey is None:
        _second_factor_failed(request, session, context, user, "a passkey")
        raise HTTPException(401, "This passkey is not known or the sign-in timed out")
    try:
        count = passkeys.verify_authentication(
            relying_party(request, context), body.credential, passkey, challenge
        )
    except passkeys.PasskeyError:
        _second_factor_failed(request, session, context, user, "a passkey")
        raise HTTPException(401, "The passkey could not be verified") from None
    passkey.sign_count = count
    passkey.last_used_at = context.clock.now()
    return _second_factor_done(
        request, response, session, context, user, row, f"the passkey {passkey.name}"
    )


# --- invitations (ADR 0020) ---

INVITE_LIMIT = 30
"""Look-ups and acceptances of invitations per client address and window. The tokens
cannot be guessed (256 bits); the limit only keeps scripted look-ups down, and leaves
room for several people behind one address."""


class InvitationInfo(BaseModel):
    valid: bool
    role: Role | None = None
    expires_at: datetime | None = None


class AcceptRequest(BaseModel):
    token: str = Field(min_length=20, max_length=128)
    username: Username
    password: Annotated[str, Field(min_length=1, max_length=4 * service.MAX_PASSWORD_LENGTH)]


def _open_invitation(session: Session, token: str, now: datetime) -> InvitationRow | None:
    row = session.scalar(
        select(InvitationRow).where(InvitationRow.token_hash == service.digest(token))
    )
    if row is None or row.used_at is not None or row.expires_at <= now:
        return None
    return row


class InvitationLookup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=20, max_length=128)


@router.post("/invitation", operation_id="getInvitation")
def get_invitation(
    body: InvitationLookup,
    request: Request,
    session: SessionDep,
    context: ContextDep,
) -> InvitationInfo:
    """Whether an invitation link still works, and as what. A POST, so the token is
    not written to access logs as part of a URL."""
    check_origin(request)
    _throttled(context, (f"invite|{_client(request)}", INVITE_LIMIT))
    row = _open_invitation(session, body.token, context.clock.now())
    if row is None:
        return InvitationInfo(valid=False)
    return InvitationInfo(valid=True, role=row.role, expires_at=row.expires_at)


@router.post("/invitation/accept", operation_id="acceptInvitation")
def accept_invitation(
    body: AcceptRequest,
    request: Request,
    response: Response,
    session: SessionDep,
    context: ContextDep,
) -> SessionView:
    """Create the invited account, once, and sign it in."""
    check_origin(request)
    _throttled(context, (f"invite|{_client(request)}", INVITE_LIMIT))
    now = context.clock.now()
    row = _open_invitation(session, body.token, now)
    if row is None:
        raise HTTPException(403, "This invitation is used, expired or revoked")
    if service.find_user(session, body.username) is not None:
        raise HTTPException(409, "This username is taken")
    if problem := service.check_password(body.password, body.username):
        raise HTTPException(422, problem)
    # Claimed by a conditional update: of two concurrent acceptances, one wins.
    if not mfa.claim(
        session,
        update(InvitationRow)
        .where(InvitationRow.id == row.id, InvitationRow.used_at.is_(None))
        .values(used_at=now, used_by=body.username),
    ):
        raise HTTPException(403, "This invitation is used, expired or revoked")
    try:
        user = service.create_user(session, body.username, body.password, now, row.role)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    known = {g.hex for g in session.scalars(select(GroupRow.id))}
    for group_id in row.group_ids:
        if uuid.UUID(group_id).hex in known:  # a group deleted since is left out
            session.add(MembershipRow(user_id=user.id, group_id=uuid.UUID(group_id)))
    new = service.start_session(
        session, user, now, client=_client(request), user_agent=_user_agent(request)
    )
    record(
        session,
        at=now,
        actor=user.username,
        action=AuditAction.ACCOUNT_CHANGED,
        outcome=AuditOutcome.SUCCESS,
        detail=f"joined as {row.role.value} (invited by {row.created_by}) from {_client(request)}",
    )
    session.commit()
    _set_cookie(request, response, new, context)
    return SessionView(
        authenticated=True,
        username=user.username,
        role=user.role,
        csrf_token=new.csrf_token,
        setup_required=False,
    )
