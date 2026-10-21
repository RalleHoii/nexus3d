from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from nexus3d.api.context import AppContext, ContextDep, SessionDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import (
    SESSION_COOKIE,
    UserDep,
    check_origin,
    require_user,
)
from nexus3d.audit.log import record
from nexus3d.auth import service
from nexus3d.domain import AuditAction, AuditOutcome

router = APIRouter(prefix="/auth", tags=["auth"], responses=PROBLEM_RESPONSES)

Username = Annotated[str, Field(pattern=service.USERNAME_PATTERN)]
Password = Annotated[str, Field(min_length=1, max_length=1024)]


class SessionView(BaseModel):
    authenticated: bool
    username: str | None = None
    csrf_token: str | None = Field(
        default=None, description="Send as X-CSRF-Token header on state-changing requests."
    )
    setup_required: bool = Field(description="No account exists yet; use /auth/setup.")
    setup_token_required: bool = Field(
        default=True, description="Setup needs the token from the server log."
    )
    setup_open_seconds: int = Field(
        default=0, description="Seconds left to create the first account without a token."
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
def get_session(request: Request, session: SessionDep, context: ContextDep) -> SessionView:
    token = request.cookies.get(SESSION_COOKIE)
    resolved = service.resolve_session(session, token, context.clock.now()) if token else None
    if resolved is None:
        if service.has_users(session):
            return SessionView(authenticated=False, setup_required=False)
        open_seconds = context.setup_token.open_seconds()
        return SessionView(
            authenticated=False,
            setup_required=True,
            setup_token_required=open_seconds == 0,
            setup_open_seconds=open_seconds,
        )
    user, row = resolved
    return SessionView(
        authenticated=True, username=user.username, csrf_token=row.csrf_token, setup_required=False
    )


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
        new = service.start_session(session, user, now)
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
        authenticated=True, username=user.username, csrf_token=new.csrf_token, setup_required=False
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
    new = service.start_session(session, user, now)
    record(
        session,
        at=now,
        actor=user.username,
        action=AuditAction.LOGIN,
        outcome=AuditOutcome.SUCCESS,
        detail=f"from {_client(request)}",
    )
    session.commit()
    _set_cookie(request, response, new, context)
    return SessionView(
        authenticated=True, username=user.username, csrf_token=new.csrf_token, setup_required=False
    )


@router.post("/logout", operation_id="logout", dependencies=[Depends(require_user)])
def logout(
    request: Request, response: Response, session: SessionDep, context: ContextDep, user: UserDep
) -> SessionView:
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
