"""Servers with a Nexus3d agent (ADR 0025): add one and get a join token, list them
with their connection, revoke or remove one; and the endpoint agents connect to.

Each server is an ``agent`` source in the settings (name and zone, exported) plus its
credentials in the database (never exported)."""

import contextlib
import secrets
import uuid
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
from nexus3d.config import MAC, MAX_EXCLUDED, NAME, AgentSourceConfig, MacAddress
from nexus3d.domain import AuditAction, AuditOutcome, ResourceType
from nexus3d.domain.addresses import console_address
from nexus3d.inventory.models import ResourceRow, SourceRow
from nexus3d.preferences import store
from nexus3d.preferences.store import Preferences

DEVICE_PREFIX = "device:"
"""External ids of discovered devices (``connectors.agent``)."""
NEIGHBOURS = "neighbours"

router = APIRouter(prefix="/agents", tags=["agents"], responses=PROBLEM_RESPONSES)
connect_router = APIRouter(prefix="/agents", tags=["agents"])

ServerName = Annotated[str, Path(pattern=NAME)]


class ServerInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(pattern=NAME)
    zone: str | None = Field(default=None, max_length=100)


class ExcludedDevice(BaseModel):
    mac: str
    name: str | None
    """The name it had when it was last shown, if it was."""


class DiscoveryView(BaseModel):
    """Devices around the server (ADR 0027)."""

    enabled: bool
    state: Literal[
        "off", "disconnected", "unsupported", "waiting", "failing", "container_only", "active"
    ]
    """Off in the console; agent not connected; agent too old or discovery off on the
    host; no report yet; the last read failed; sees only its container network; or
    reading the host's."""
    devices: int
    reported_at: datetime | None
    excluded: list[ExcludedDevice]


class DiscoveryInput(BaseModel):
    """A change, applied to the stored state: nothing another admin did in the
    meantime is overwritten."""

    model_config = ConfigDict(extra="forbid")
    enabled: bool | None = None
    include: list[MacAddress] = Field(default_factory=list, max_length=MAX_EXCLUDED)
    """Excluded devices to show again."""


class ExcludeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resource_id: uuid.UUID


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
    discovery: DiscoveryView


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
        discovery=_discovery(session, context, config, live is not None),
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


def _device_rows(session: Session, source: str) -> list[ResourceRow]:
    return list(
        session.scalars(
            select(ResourceRow)
            .join(SourceRow, SourceRow.id == ResourceRow.source_id)
            .where(
                SourceRow.name == source,
                ResourceRow.type == ResourceType.DEVICE,
                ResourceRow.external_id.startswith(DEVICE_PREFIX),
            )
        )
    )


def _discovery(
    session: Session, context: AppContext, config: AgentSourceConfig, connected: bool
) -> DiscoveryView:
    rows = _device_rows(session, config.name)
    hood = context.discovery
    excluded = [
        ExcludedDevice(mac=m, name=hood.label(m) if hood else None) for m in config.excluded
    ]
    shown = sum(1 for r in rows if r.removed_at is None)
    summary = hood.summary(config.name, context.clock.now()) if hood else None
    state: Literal[
        "off", "disconnected", "unsupported", "waiting", "failing", "container_only", "active"
    ]
    if not config.discovery:
        state = "off"
    elif not connected:
        state = "disconnected"
    elif not _hub(context).offers(config.name, NEIGHBOURS):
        state = "unsupported"
    elif summary is None:
        state = "waiting"
    elif summary.failing:
        state = "failing"
    else:
        state = "active" if summary.sees_lan else "container_only"
    return DiscoveryView(
        enabled=config.discovery,
        state=state,
        devices=shown,
        reported_at=summary.reported_at if summary else None,
        excluded=excluded,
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


class AgentAddress(BaseModel):
    url: str | None
    """Where servers reach the console, for the agent's command; None: the address the
    page is open at."""
    pinned: bool = False
    """Fixed by ``NEXUS3D_AGENT_URL``."""


class AgentAddressInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str | None = Field(default=None, max_length=300)


def _address(context: AppContext, preferences: Preferences) -> AgentAddress:
    if context.pinned.agent_url is not None:
        return AgentAddress(url=context.pinned.agent_url, pinned=True)
    return AgentAddress(url=preferences.agent_url)


@router.get("/address", operation_id="getAgentAddress")
def get_agent_address(session: SessionDep, context: ContextDep, _: AdminDep) -> AgentAddress:
    """The address servers in another network reach the console at (a Tailscale name,
    a gateway); unset, the command uses the address the page is open at."""
    return _address(context, store.load(session))


@router.put("/address", operation_id="setAgentAddress")
async def set_agent_address(
    body: AgentAddressInput, context: ContextDep, user: AdminDep
) -> AgentAddress:
    if context.pinned.agent_url is not None:
        raise HTTPException(409, "Set by the operator (NEXUS3D_AGENT_URL)")
    url = (body.url or "").strip() or None
    if url is not None:
        try:
            url = console_address(url)
        except ValueError as exc:
            raise HTTPException(422, f"The address {exc}") from None
    await apply_change(
        context,
        user,
        lambda p, _: Changed(
            p.model_copy(update={"agent_url": url}),
            f"servers reach the console at {url or 'the address the page is open at'}",
        ),
    )
    with context.session_factory() as session:
        return _address(context, store.load(session))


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


def _replace(p: Preferences, config: AgentSourceConfig) -> Preferences:
    return p.model_copy(
        update={"sources": [config if s.name == config.name else s for s in p.sources]}
    )


@router.put("/{name}/discovery", operation_id="setDiscovery")
async def set_discovery(
    name: ServerName,
    body: DiscoveryInput,
    session: SessionDep,
    context: ContextDep,
    user: AdminDep,
) -> ServerView:
    """Turn discovery on or off for the server, or show excluded devices again."""
    _, fixed = _server(session, context, name)
    if fixed:
        raise HTTPException(409, "This server is declared in nexus.yaml: change it there")
    session.rollback()

    def change(p: Preferences, _key: str | None) -> Changed:
        current = next(
            (s for s in p.sources if isinstance(s, AgentSourceConfig) and s.name == name), None
        )
        if current is None:
            raise HTTPException(404, "No such server")
        enabled = current.discovery if body.enabled is None else body.enabled
        excluded = sorted(set(current.excluded) - set(body.include))
        updated = current.model_copy(update={"discovery": enabled, "excluded": excluded})
        parts = [] if body.enabled is None else [f"discovery {'on' if enabled else 'off'}"]
        if body.include:
            parts.append(f"included again: {', '.join(sorted(set(body.include)))}")
        detail = f"server {name}: {'; '.join(parts) or 'unchanged'}"
        return Changed(_replace(p, updated), detail)

    await apply_change(context, user, change)
    session.expire_all()
    config, fixed = _server(session, context, name)
    return _view(session, context, config, fixed)


@router.post("/exclude", operation_id="excludeDevice", status_code=status.HTTP_204_NO_CONTENT)
async def exclude_device(
    body: ExcludeInput, session: SessionDep, context: ContextDep, user: AdminDep
) -> None:
    """Hide a discovered device for good, under every server that sees it."""
    row = session.get(ResourceRow, body.resource_id)
    source = session.get(SourceRow, row.source_id) if row is not None else None
    if (
        row is None
        or source is None
        or row.type != ResourceType.DEVICE
        or not row.external_id.startswith(DEVICE_PREFIX)
        or (row.attributes or {}).get("discovered") is None
    ):
        raise HTTPException(404, "No such discovered device")
    mac = row.external_id.removeprefix(DEVICE_PREFIX)
    servers = _servers(context, store.load(session))
    if source.name not in servers or not MAC.fullmatch(mac):
        raise HTTPException(404, "No such discovered device")
    seen = {source.name}
    if context.discovery is not None:
        seen |= set(context.discovery.seen_by(mac, context.clock.now()))
    # Where it is excluded already, nothing is to change (a server in nexus.yaml too).
    targets = sorted(n for n in seen if n in servers and mac not in servers[n][0].excluded)
    if fixed := [n for n in targets if servers[n][1]]:
        raise HTTPException(
            409, f"Seen by a server declared in nexus.yaml ({', '.join(fixed)}): exclude it there"
        )
    session.rollback()

    def change(p: Preferences, _key: str | None) -> Changed:
        sources = [
            s.model_copy(update={"excluded": sorted({*s.excluded, mac})})
            if isinstance(s, AgentSourceConfig) and s.name in targets
            else s
            for s in p.sources
        ]
        detail = f"device {mac} excluded from discovery on {', '.join(targets) or 'none'}"

        def gone(s: Session) -> None:
            # Gone at once, also while a server's sync fails (its agent offline).
            s.execute(
                delete(ResourceRow).where(
                    ResourceRow.external_id == f"{DEVICE_PREFIX}{mac}",
                    ResourceRow.source_id.in_(
                        select(SourceRow.id).where(SourceRow.name.in_(sorted(seen)))
                    ),
                )
            )

        return Changed(p.model_copy(update={"sources": sources}), detail, also=gone)

    await apply_change(context, user, change)
