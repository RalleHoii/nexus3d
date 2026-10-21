"""Authentication and CSRF protection for the HTTP API (ADR 0010)."""

from dataclasses import dataclass
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request

from nexus3d.api.context import ContextDep, SessionDep
from nexus3d.auth.service import resolve_session, tokens_match

SESSION_COOKIE = "nexus3d_session"
CSRF_HEADER = "X-CSRF-Token"
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


@dataclass(frozen=True, slots=True)
class CurrentUser:
    id: str
    username: str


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


def require_user(request: Request, session: SessionDep, context: ContextDep) -> CurrentUser:
    token = request.cookies.get(SESSION_COOKIE)
    resolved = resolve_session(session, token, context.clock.now()) if token else None
    if resolved is None:
        raise HTTPException(401, "Not signed in", headers={"WWW-Authenticate": "Cookie"})
    user, row = resolved
    if request.method not in _SAFE_METHODS:
        check_origin(request)
        sent = request.headers.get(CSRF_HEADER, "")
        if not sent or not tokens_match(sent, row.csrf_token):
            raise HTTPException(403, "Missing or invalid CSRF token")
    current = CurrentUser(id=str(user.id), username=user.username)
    # End the read: the connection goes back to the pool instead of being held while
    # the request waits, e.g. for the settings lock.
    session.rollback()
    return current


UserDep = Annotated[CurrentUser, Depends(require_user)]
