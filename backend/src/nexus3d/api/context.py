from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from nexus3d.auth.service import LoginThrottle, SetupToken
from nexus3d.db import SessionFactory
from nexus3d.diagnosis.service import DiagnosisService
from nexus3d.domain import Capability
from nexus3d.domain.clock import Clock
from nexus3d.incidents.broadcast import Broadcaster
from nexus3d.simulation import SimulationController


@dataclass(frozen=True, slots=True)
class AppContext:
    session_factory: SessionFactory
    clock: Clock
    capabilities: dict[str, frozenset[Capability]]
    """Declared connector capabilities per source name."""
    broadcaster: Broadcaster
    simulation: SimulationController | None
    setup_token: SetupToken
    throttle: LoginThrottle
    cookie_secure: bool
    allowed_origins: frozenset[str]
    diagnosis: DiagnosisService


def get_context(request: Request) -> AppContext:
    context: AppContext = request.app.state.context
    return context


def get_session(context: Annotated[AppContext, Depends(get_context)]) -> Iterator[Session]:
    with context.session_factory() as session:
        yield session


ContextDep = Annotated[AppContext, Depends(get_context)]
SessionDep = Annotated[Session, Depends(get_session)]
