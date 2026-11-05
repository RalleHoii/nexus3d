"""Health (open, for load balancers and container checks) and metrics (Prometheus,
with a token): Nexus3d watching itself (phase 2 plan §9.3)."""

import hmac
from typing import Annotated, Literal

from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError

from nexus3d import __version__
from nexus3d.alerts.models import AlertRow, AlertState, DeliveryRow, DeliveryState
from nexus3d.api.context import AppContext, ContextDep
from nexus3d.api.security import SESSION_COOKIE
from nexus3d.auth.service import resolve_session
from nexus3d.domain import IncidentState
from nexus3d.incidents.models import IncidentRow
from nexus3d.inventory.models import ResourceRow, SourceRow
from nexus3d.inventory.queries import current_state

router = APIRouter(tags=["system"])


class HealthChecks(BaseModel):
    database: Literal["ok", "failed"]
    sync: Literal["ok", "stalled"]
    """Every source read within the last few rounds."""


class Health(BaseModel):
    status: Literal["ok", "degraded", "failed"]
    version: str | None = Field(
        default=None, description="Only for a session or the metrics token."
    )
    checks: HealthChecks | None = Field(
        default=None, description="Only for a session or the metrics token."
    )


def _database(context: AppContext) -> bool:
    try:
        with context.session_factory() as session:
            session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        return False
    return True


def _known(request: Request, context: AppContext, authorization: str | None) -> bool:
    """A signed-in user or the metrics token: they see the version and the checks."""
    token = context.metrics_token
    given = (authorization or "").removeprefix("Bearer ").strip()
    if token is not None and given:
        return hmac.compare_digest(given.encode(), token.get_secret_value().encode())
    if not request.cookies.get(SESSION_COOKIE):
        return False
    try:
        with context.session_factory() as session:
            found = resolve_session(session, request.cookies[SESSION_COOKIE], context.clock.now())
    except SQLAlchemyError:
        return False
    # As for every other route: a disabled account or one still owing its second
    # factor counts as not signed in.
    return found is not None and found[0].disabled_at is None and not found[1].pending_mfa


@router.get(
    "/health",
    operation_id="getHealth",
    response_model_exclude_none=True,
    responses={503: {"model": Health, "description": "The database cannot be read"}},
)
def get_health(
    request: Request,
    context: ContextDep,
    response: Response,
    authorization: Annotated[str | None, Header()] = None,
) -> Health:
    """The status for anyone (load balancers, container checks); the version and the
    coarse checks (no names) only for a session or the metrics token (finding 5 of
    2026-11-05). 503 when the database cannot be read."""
    database = _database(context)
    sync: Literal["ok", "stalled"] = "stalled" if context.stalled() is not None else "ok"
    if not database:
        response.status_code = 503
    status: Literal["ok", "degraded", "failed"] = (
        "failed" if not database else "degraded" if sync == "stalled" else "ok"
    )
    if not _known(request, context, authorization):
        return Health(status=status)
    return Health(
        status=status,
        version=__version__,
        checks=HealthChecks(database="ok" if database else "failed", sync=sync),
    )


def _label(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def _metrics(context: AppContext) -> str:
    now = context.clock.now()
    lines = [
        "# HELP nexus3d_info Nexus3d version.",
        "# TYPE nexus3d_info gauge",
        f'nexus3d_info{{version="{_label(__version__)}"}} 1',
    ]

    def gauge(name: str, help_: str, values: list[tuple[str, float]]) -> None:
        lines.extend([f"# HELP {name} {help_}", f"# TYPE {name} gauge"])
        lines.extend(f"{name}{labels} {value:g}" for labels, value in values)

    with context.session_factory() as session:
        # Only what is configured now: a removed source's row stays, its series not.
        configured = list(context.live.capabilities)
        sources = list(
            session.scalars(
                select(SourceRow).where(SourceRow.name.in_(configured)).order_by(SourceRow.name)
            )
        )
        gauge(
            "nexus3d_source_up",
            "1 when the source's last sync worked.",
            [(f'{{source="{_label(s.name)}"}}', 0 if s.last_sync_error else 1) for s in sources],
        )
        gauge(
            "nexus3d_source_last_sync_age_seconds",
            "Seconds since the source was last read.",
            [
                (f'{{source="{_label(s.name)}"}}', (now - s.last_sync_at).total_seconds())
                for s in sources
                if s.last_sync_at
            ],
        )
        counts: dict[str, int] = {}
        for state in current_state(session, now).values():
            counts[state.status.value] = counts.get(state.status.value, 0) + 1
        total = session.scalar(
            select(func.count()).select_from(ResourceRow).where(ResourceRow.removed_at.is_(None))
        )
        counts["unknown"] = counts.get("unknown", 0) + (total or 0) - sum(counts.values())
        gauge(
            "nexus3d_resources",
            "Resources by status.",
            [(f'{{status="{k}"}}', float(v)) for k, v in sorted(counts.items())],
        )
        open_incidents = session.scalar(
            select(func.count())
            .select_from(IncidentRow)
            .where(IncidentRow.state == IncidentState.OPEN)
        )
        gauge("nexus3d_incidents_open", "Open incidents.", [("", float(open_incidents or 0))])
        firing = session.scalar(
            select(func.count()).select_from(AlertRow).where(AlertRow.state == AlertState.FIRING)
        )
        gauge("nexus3d_alerts_firing", "Firing alerts.", [("", float(firing or 0))])
        failed = session.scalar(
            select(func.count())
            .select_from(DeliveryRow)
            .where(DeliveryRow.state == DeliveryState.FAILED)
        )
        gauge(
            "nexus3d_alert_deliveries_failed",
            "Alert messages that could not be sent (kept ones).",
            [("", float(failed or 0))],
        )
    connected = len(context.agents.connected()) if context.agents else 0
    gauge("nexus3d_agents_connected", "Servers whose agent is connected.", [("", float(connected))])
    stalled = context.stalled()
    gauge(
        "nexus3d_sync_stalled", "1 when the sync loop has stalled.", [("", 1.0 if stalled else 0.0)]
    )
    return "\n".join(lines) + "\n"


@router.get("/metrics", include_in_schema=False)
def get_metrics(
    context: ContextDep, authorization: Annotated[str | None, Header()] = None
) -> Response:
    """Prometheus text format, only with ``NEXUS3D_METRICS_TOKEN`` as a bearer token."""
    token = context.metrics_token
    if token is None:
        raise HTTPException(404, "Not found")
    given = (authorization or "").removeprefix("Bearer ").strip()
    if not hmac.compare_digest(given.encode(), token.get_secret_value().encode()):
        raise HTTPException(401, "A bearer token is needed")
    return Response(_metrics(context), media_type="text/plain; version=0.0.4; charset=utf-8")
