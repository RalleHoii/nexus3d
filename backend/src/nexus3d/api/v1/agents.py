"""Servers with a Nexus3d agent (ADR 0025): add one and get a join token, list them
with their connection, revoke or remove one; and the endpoint agents connect to.

Each server is an ``agent`` source in the settings (name and zone, exported) plus its
credentials in the database (never exported)."""

import contextlib
import secrets
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, WebSocket, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session
from starlette.websockets import WebSocketDisconnect

from nexus3d.agents.hub import TOKEN_VALID, AgentHub, token_hash
from nexus3d.agents.models import AgentRow
from nexus3d.api.context import AppContext, ContextDep, SessionDep
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import AdminDep, CurrentUser
from nexus3d.api.v1.changes import Changed, apply_change
from nexus3d.audit.log import record
from nexus3d.config import NAME, AgentSourceConfig
from nexus3d.domain import AuditAction, AuditOutcome, ResourceType
from nexus3d.inventory.models import ResourceRow, SourceRow
from nexus3d.preferences import store
from nexus3d.preferences.store import Preferences

router = APIRouter(prefix="/agents", tags=["agents"], responses=PROBLEM_RESPONSES)
connect_router = APIRouter(prefix="/agents", tags=["agents"])

ServerName = Annotated[str, Path(pattern=NAME)]


class ServerInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(pattern=NAME)
    zone: str | None = Field(default=None, max_length=100)


class ServerView(BaseModel):
    name: str
    zone: str | None
    state: Literal["waiting", "connected", "disconnected", "revoked"]
    """Waiting for its agent to enrol, connected now, or not."""
    fixed: bool
    """Declared in ``nexus.yaml``: removed there, not here."""
    version: str | None
    enrolled_at: datetime | None
    last_seen_at: datetime | None
    token_expires_at: datetime | None
    """While a join token is open."""
    containers: int


class JoinView(BaseModel):
    server: ServerView
    token: str
    """The one-time join token: shown once, valid for an hour."""


def _hub(context: AppContext) -> AgentHub:
    if context.agents is None:
        raise HTTPException(409, "Agents are not available")
    return context.agents


def _servers(context: AppContext, p: Preferences) -> dict[str, tuple[AgentSourceConfig, bool]]:
    """Every agent source in effect: name -> (config, set in nexus.yaml)."""
    out = {
        s.name: (s, True) for s in context.pinned.file_sources if isinstance(s, AgentSourceConfig)
    }
    for s in p.sources:
        if isinstance(s, AgentSourceConfig) and s.name not in out:
            out[s.name] = (s, False)
    return out


def _view(
    session: Session, context: AppContext, config: AgentSourceConfig, fixed: bool
) -> ServerView:
    row = session.scalar(select(AgentRow).where(AgentRow.source == config.name))
    live = _hub(context).state(config.name)
    now = context.clock.now()
    open_token = row is not None and row.token_expires_at is not None and row.token_expires_at > now
    if live is not None:
        state: Literal["waiting", "connected", "disconnected", "revoked"] = "connected"
    elif row is not None and row.revoked_at is not None and row.public_key is None:
        state = "revoked"
    elif row is None or row.public_key is None:
        state = "waiting"
    else:
        state = "disconnected"
    containers = session.scalar(
        select(func.count())
        .select_from(ResourceRow)
        .join(SourceRow, SourceRow.id == ResourceRow.source_id)
        .where(
            SourceRow.name == config.name,
            ResourceRow.type == ResourceType.CONTAINER,
            ResourceRow.removed_at.is_(None),
        )
    )
    return ServerView(
        name=config.name,
        zone=config.zone,
        state=state,
        fixed=fixed,
        version=(live.version if live else row.version if row else None) or None,
        enrolled_at=row.enrolled_at if row else None,
        last_seen_at=live.last_seen_at if live else row.last_seen_at if row else None,
        token_expires_at=row.token_expires_at if row and open_token else None,
        containers=containers or 0,
    )


def _audit(session: Session, context: AppContext, user: CurrentUser, detail: str) -> None:
    record(
        session,
        at=context.clock.now(),
        actor=user.username,
        action=AuditAction.AGENT_CHANGED,
        outcome=AuditOutcome.SUCCESS,
        detail=detail,
    )


def _new_token(session: Session, context: AppContext, name: str) -> str:
    """A fresh join token for the server (any open one is replaced)."""
    token = secrets.token_urlsafe(32)
    row = session.scalar(select(AgentRow).where(AgentRow.source == name))
    if row is None:
        row = AgentRow(source=name, created_at=context.clock.now())
        session.add(row)
    row.token_hash = token_hash(token)
    row.token_expires_at = context.clock.now() + TOKEN_VALID
    return token


@router.get("", operation_id="listServers")
def list_servers(session: SessionDep, context: ContextDep, _: AdminDep) -> list[ServerView]:
    """Servers with an agent, and whether each is connected."""
    servers = _servers(context, store.load(session))
    return [_view(session, context, c, fixed) for c, fixed in servers.values()]


@router.post("", operation_id="addServer", status_code=status.HTTP_201_CREATED)
async def add_server(
    body: ServerInput, session: SessionDep, context: ContextDep, user: AdminDep
) -> JoinView:
    """Add a server and get its one-time join token."""
    _hub(context)
    config = AgentSourceConfig(kind="agent", name=body.name, zone=body.zone or None)
    token: dict[str, str] = {}

    def change(p: Preferences, _key: str | None) -> Changed:
        names = (
            {s.name for s in p.sources} | {"demo"} | {s.name for s in context.pinned.file_sources}
        )
        if config.name in names:
            raise HTTPException(409, f"A source named {config.name!r} exists already")

        def also(s: Session) -> None:
            s.execute(delete(AgentRow).where(AgentRow.source == config.name))
            token["value"] = _new_token(s, context, config.name)
            _audit(s, context, user, f"server {config.name} added, join token issued")

        return Changed(
            p.model_copy(update={"sources": [*p.sources, config]}),
            f"server {config.name} added",
            also=also,
        )

    await apply_change(context, user, change)
    session.expire_all()
    return JoinView(server=_view(session, context, config, False), token=token["value"])


def _server(session: Session, context: AppContext, name: str) -> tuple[AgentSourceConfig, bool]:
    found = _servers(context, store.load(session)).get(name)
    if found is None:
        raise HTTPException(404, "No such server")
    return found


@router.post("/{name}/token", operation_id="newJoinToken")
def new_join_token(
    name: ServerName, session: SessionDep, context: ContextDep, user: AdminDep
) -> JoinView:
    """A new one-time join token: for a server that was imported or revoked, or to
    move it to a new key (start the agent with a fresh volume)."""
    config, fixed = _server(session, context, name)
    token = _new_token(session, context, name)
    _audit(session, context, user, f"server {name}: join token issued")
    session.commit()
    return JoinView(server=_view(session, context, config, fixed), token=token)


@router.post("/{name}/revoke", operation_id="revokeServer")
async def revoke_server(
    name: ServerName, session: SessionDep, context: ContextDep, user: AdminDep
) -> ServerView:
    """Disconnect the agent at once and refuse its key from now on."""
    config, fixed = _server(session, context, name)
    row = session.scalar(select(AgentRow).where(AgentRow.source == name))
    if row is not None:
        row.public_key = row.token_hash = row.token_expires_at = None
        row.revoked_at = context.clock.now()
    _audit(session, context, user, f"server {name} revoked")
    session.commit()
    await _hub(context).disconnect(name)
    return _view(session, context, config, fixed)


@router.delete("/{name}", operation_id="removeServer", status_code=status.HTTP_204_NO_CONTENT)
async def remove_server(
    name: ServerName, session: SessionDep, context: ContextDep, user: AdminDep
) -> None:
    """Remove the server, its credentials and what was read from it."""
    _, fixed = _server(session, context, name)
    if fixed:
        raise HTTPException(409, "This server is declared in nexus.yaml")
    session.rollback()

    def change(p: Preferences, _key: str | None) -> Changed:
        def also(s: Session) -> None:
            s.execute(delete(AgentRow).where(AgentRow.source == name))
            _audit(s, context, user, f"server {name} removed")

        sources = [s for s in p.sources if s.name != name]
        return Changed(
            p.model_copy(update={"sources": sources}), f"server {name} removed", also=also
        )

    await apply_change(context, user, change)
    await _hub(context).disconnect(name)


class _Socket:
    """A Starlette WebSocket as the hub's channel: text messages only."""

    def __init__(self, websocket: WebSocket) -> None:
        self._ws = websocket

    async def send(self, text: str) -> None:
        await self._ws.send_text(text)

    async def receive(self) -> str:
        message = await self._ws.receive()
        if message["type"] == "websocket.disconnect":
            raise ConnectionError("disconnected")
        return str(message.get("text") or "")  # binary frames read as nothing

    async def close(self, code: int) -> None:
        with contextlib.suppress(RuntimeError):
            await self._ws.close(code)


@connect_router.websocket("/connect")
async def connect(websocket: WebSocket) -> None:
    """Where agents connect (no session: they sign a challenge instead). Browsers are
    turned away: they send an Origin, agents do not."""
    context: AppContext = websocket.app.state.context
    if context.agents is None or websocket.headers.get("origin"):
        await websocket.close(1008)
        return
    await websocket.accept()
    with contextlib.suppress(WebSocketDisconnect):
        await context.agents.serve(_Socket(websocket))
