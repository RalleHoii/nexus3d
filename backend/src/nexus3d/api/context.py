import asyncio
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, Protocol

from fastapi import Depends, Request
from pydantic import SecretStr
from sqlalchemy.orm import Session

from nexus3d.agents.hub import AgentHub
from nexus3d.alerts.service import AlertService
from nexus3d.auth.oidc import OidcClient
from nexus3d.auth.service import LoginThrottle, SetupToken
from nexus3d.backup import BackupService
from nexus3d.chat.service import ChatService
from nexus3d.config import SourceConfig
from nexus3d.db import SessionFactory
from nexus3d.diagnosis.service import DiagnosisService
from nexus3d.domain import Capability, CheckRecord, Load
from nexus3d.domain.clock import Clock
from nexus3d.domain.egress import EgressGuard
from nexus3d.incidents.broadcast import Broadcaster
from nexus3d.push.service import PushService
from nexus3d.rehearsal.player import Player
from nexus3d.simulation import SimulationController
from nexus3d.updates import UpdateChecker
from nexus3d.vault import Vault


class DiscoverySummary(Protocol):
    @property
    def reported_at(self) -> datetime | None: ...
    @property
    def sees_lan(self) -> bool: ...
    @property
    def devices(self) -> int: ...
    @property
    def failing(self) -> bool: ...


class DiscoveryState(Protocol):
    """The agents' findings as the console shows them (``connectors.discovery``)."""

    def summary(self, source: str, now: datetime) -> DiscoverySummary | None: ...

    def seen_by(self, mac: str, now: datetime) -> list[str]: ...

    def label(self, mac: str) -> str | None: ...


@dataclass(slots=True)
class LiveState:
    """What the current configuration produced; replaced when settings change."""

    capabilities: dict[str, frozenset[Capability]] = field(default_factory=dict)
    """Declared connector capabilities per source name."""
    simulation: SimulationController | None = None
    demo: bool = False
    behind_proxy: bool = False
    """Forwarded headers from proxies on private networks are trusted."""
    ai_enabled: bool = True
    """The console uses AI (ADR 0026); off, no request goes to a provider."""


@dataclass(frozen=True, slots=True)
class Pinned:
    """Settings the operator fixed outside the console (environment, ``nexus.yaml``).
    The console shows them but cannot change them (ADR 0015)."""

    demo: bool
    assistant: bool
    proxy: bool
    file_sources: tuple[SourceConfig, ...] = ()
    require_2fa: bool = False
    """``NEXUS3D_REQUIRE_2FA_ADMINS``: administrators need a second factor (ADR 0021)."""
    backup: bool = False
    """``NEXUS3D_BACKUP_*``: the automatic database copies."""
    ai: bool = False
    """``NEXUS3D_AI_ENABLED``: whether the console uses AI at all (ADR 0026)."""
    egress_lan: bool = False
    """``NEXUS3D_EGRESS_LAN``: whether checks may reach private networks."""
    egress_loopback: bool = False
    """``NEXUS3D_EGRESS_LOOPBACK``: whether checks may reach this machine."""
    agent_url: str | None = None
    """``NEXUS3D_AGENT_URL``: the address servers reach the console at."""


@dataclass(frozen=True, slots=True)
class AppContext:
    session_factory: SessionFactory
    clock: Clock
    live: LiveState
    pinned: Pinned
    reconfigure: Callable[[], Awaitable[None]]
    """Apply changed console settings: rebuild sources and the AI assistant."""
    broadcaster: Broadcaster
    setup_token: SetupToken
    throttle: LoginThrottle
    cookie_secure: bool
    allowed_origins: frozenset[str]
    diagnosis: DiagnosisService
    vault: Vault
    """Seals and opens secrets at rest (ADR 0022)."""
    webauthn_rp_id: str | None = None
    chats: ChatService | None = None
    """Answers of the assistant chat (ADR 0026)."""
    alerts: AlertService | None = None
    agents: AgentHub | None = None
    """Live links of servers with a Nexus3d agent (ADR 0025)."""
    discovery: DiscoveryState | None = None
    """What the agents found around their hosts (ADR 0027)."""
    rehearsal: Player | None = None
    updates: UpdateChecker | None = None
    """Rehearsals of failures on the own inventory (ADR 0028); None: simulation off."""
    stalled: Callable[[], float | None] = lambda: None
    """Seconds the sync loop has stalled, or None."""
    backups: BackupService | None = None
    """Automatic copies of the database (SQLite only)."""
    load: Callable[[], Mapping[tuple[str, str], Load]] = lambda: {}
    """The latest load by source name and external id (ADR 0018)."""
    load_max_age: float = 180.0
    checks: Callable[[str, str], Sequence[CheckRecord]] = lambda _source, _id: []
    """The last checks of a resource by source name and external id (memory only)."""
    """Seconds after which a reading is not shown (several sync rounds)."""
    metrics_token: SecretStr | None = None
    push: PushService | None = None
    """Push notifications to browsers (ADR 0034)."""
    oidc: OidcClient | None = None
    """Single sign-on (ADR 0033); None: off."""
    oidc_name: str = "single sign-on"
    forward_auth: tuple[str, SecretStr] | None = None
    """The user-name header and the proxy's secret (ADR 0033); None: off."""
    """``NEXUS3D_METRICS_TOKEN``: ``/api/v1/metrics`` answers only with it."""
    """``NEXUS3D_WEBAUTHN_RP_ID``; default: the host the console is served from."""
    writes: asyncio.Lock = field(default_factory=asyncio.Lock)
    egress: EgressGuard = field(default_factory=EgressGuard)
    """Where checks, alert channels and the AI may connect (finding 1 of 2026-11-05)."""
    """Settings changes wait here, not in a worker thread holding a connection."""


def get_context(request: Request) -> AppContext:
    context: AppContext = request.app.state.context
    return context


def get_session(context: Annotated[AppContext, Depends(get_context)]) -> Iterator[Session]:
    with context.session_factory() as session:
        yield session


ContextDep = Annotated[AppContext, Depends(get_context)]
SessionDep = Annotated[Session, Depends(get_session)]
