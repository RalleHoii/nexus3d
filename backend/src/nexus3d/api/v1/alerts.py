"""Alerts (ADR 0023): open alerts and their history for everyone in their area;
acknowledging and silences for operators; channels and rules for administrators."""

import uuid
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal, Self

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from nexus3d.alerts import channels as ch
from nexus3d.alerts.engine import MAX_SILENCE, active_silences
from nexus3d.alerts.models import (
    AlertRow,
    AlertState,
    ChannelKind,
    ChannelRow,
    DeliveryRow,
    DeliveryState,
    MessageKind,
    RuleRow,
    SilenceRow,
    Trigger,
)
from nexus3d.alerts.service import AlertService, secret_name
from nexus3d.api import scope as area
from nexus3d.api.context import AppContext, ContextDep, SessionDep
from nexus3d.api.egress import refuse_target, url_target
from nexus3d.api.problems import PROBLEM_RESPONSES
from nexus3d.api.security import AdminDep, CurrentUser, OperatorDep, UserDep
from nexus3d.audit.log import record
from nexus3d.config import NAME, DisplayText
from nexus3d.domain import AuditAction, AuditOutcome, Role, Status
from nexus3d.inventory.models import ResourceRow

router = APIRouter(prefix="/alerts", tags=["alerts"], responses=PROBLEM_RESPONSES)

ChannelName = Annotated[str, Field(pattern=NAME)]
TEST_LIMIT = 10
"""Test messages per channel and window."""


# --- views ---


class DeliveryView(BaseModel):
    channel: str | None
    kind: MessageKind
    state: DeliveryState
    error: str | None
    at: datetime


class AlertView(BaseModel):
    id: uuid.UUID
    rule: str
    trigger: Trigger
    state: AlertState
    title: str
    severity: Status
    zones: list[str] | None
    resource_ids: list[uuid.UUID]
    incident_id: uuid.UUID | None
    simulated: bool
    silenced: bool
    started_at: datetime
    fired_at: datetime | None
    resolved_at: datetime | None
    acknowledged_at: datetime | None
    acknowledged_by: str | None
    deliveries: list[DeliveryView]
    """Administrators only (channel names are their configuration)."""


class SilenceView(BaseModel):
    id: uuid.UUID
    zone: str | None
    resource_id: uuid.UUID | None
    resource_name: str | None
    reason: str
    starts_at: datetime
    ends_at: datetime
    created_by: str


class ChannelView(BaseModel):
    id: uuid.UUID
    name: str
    kind: ChannelKind
    enabled: bool
    settings: dict[str, Any]
    secret_set: bool
    """The webhook URL, bot token or password is stored; it is never shown."""
    last_state: DeliveryState | None
    last_error: str | None
    last_at: datetime | None


class Scope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["all", "zones", "resources", "tags"] = "all"
    values: list[Annotated[DisplayText, Field(min_length=1, max_length=100)]] = Field(
        default_factory=list, max_length=100
    )


class RuleInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: ChannelName
    enabled: bool = True
    trigger: Trigger
    scope: Scope = Field(default_factory=Scope)
    channel_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)
    delay_seconds: int = Field(default=120, ge=0, le=86400)
    repeat_minutes: int = Field(default=0, ge=0, le=10080)
    notify_resolved: bool = True


class RuleView(RuleInput):
    id: uuid.UUID


class ChannelInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: ChannelName
    kind: ChannelKind
    enabled: bool = True
    settings: dict[str, Any] = Field(default_factory=dict)
    secret: SecretStr | None = None
    """Webhook URL, bot token or SMTP password; write-only. Left out on a change: kept.
    Empty on a change: removed (e-mail only)."""


class SilenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    zone: Annotated[DisplayText, Field(min_length=1, max_length=100)] | None = None
    resource_id: uuid.UUID | None = None
    reason: Annotated[DisplayText, Field(min_length=1, max_length=200)]
    minutes: int = Field(ge=1, le=int(MAX_SILENCE.total_seconds() // 60))

    @model_validator(mode="after")
    def _one(self) -> Self:
        if (self.resource_id is None) == (self.zone is None):
            raise ValueError("silence either a zone or a resource")
        return self


MAX_DELIVERIES_SHOWN = 50
"""Per alert in the list; the first ones (the alert and its first repeats)."""


class TestResult(BaseModel):
    sent: bool
    error: str | None


# --- helpers ---


def _service(context: AppContext) -> AlertService:
    if context.alerts is None:
        raise HTTPException(503, "Alerts are not running")
    return context.alerts


def _audit(
    session: Session, context: AppContext, user: CurrentUser, action: AuditAction, detail: str
) -> None:
    record(
        session,
        at=context.clock.now(),
        actor=user.username,
        action=action,
        outcome=AuditOutcome.SUCCESS,
        detail=detail[:1000],
    )


def _sees(alert: AlertRow, user: CurrentUser) -> bool:
    """Shown when its zones lie within the user's (ADR 0020); alerts without zones
    (sources, resources without a zone) only to users who see everything."""
    if user.everything:
        return True
    return bool(alert.zones) and set(alert.zones or []) <= (user.zones or frozenset())


def _deliveries(
    session: Session, alerts: list[AlertRow], channel_names: dict[uuid.UUID, str]
) -> dict[uuid.UUID, list[DeliveryView]]:
    """The first 50 deliveries of each alert, in one query (an alert repeated for weeks
    has thousands)."""
    if not alerts:
        return {}
    order = func.row_number().over(
        partition_by=DeliveryRow.alert_id, order_by=(DeliveryRow.created_at, DeliveryRow.id)
    )
    ranked = (
        select(DeliveryRow.id, order.label("n"))
        .where(DeliveryRow.alert_id.in_([a.id for a in alerts]))
        .subquery()
    )
    rows = session.scalars(
        select(DeliveryRow)
        .join(ranked, ranked.c.id == DeliveryRow.id)
        .where(ranked.c.n <= MAX_DELIVERIES_SHOWN)
        .order_by(DeliveryRow.created_at, DeliveryRow.id)
    )
    out: dict[uuid.UUID, list[DeliveryView]] = {}
    for d in rows:
        if d.alert_id is None:
            continue
        out.setdefault(d.alert_id, []).append(
            DeliveryView(
                channel=channel_names.get(d.channel_id) if d.channel_id else None,
                kind=d.kind,
                state=d.state,
                error=d.error,
                at=d.sent_at or d.next_attempt_at,
            )
        )
    return out


def _alert_view(
    alert: AlertRow, rules: dict[uuid.UUID, RuleRow], deliveries: list[DeliveryView]
) -> AlertView:
    rule = rules[alert.rule_id]
    kind, _, target = alert.key.partition(":")
    return AlertView(
        id=alert.id,
        rule=rule.name,
        trigger=rule.trigger,
        state=alert.state,
        title=alert.title,
        severity=alert.severity,
        zones=alert.zones,
        resource_ids=[uuid.UUID(r) for r in alert.resource_ids],
        incident_id=uuid.UUID(target) if kind == "incident" else None,
        simulated=alert.simulated,
        silenced=alert.silenced,
        started_at=alert.started_at,
        fired_at=alert.fired_at,
        resolved_at=alert.resolved_at,
        acknowledged_at=alert.acknowledged_at,
        acknowledged_by=alert.acknowledged_by,
        deliveries=deliveries,
    )


# --- alerts ---


@router.get("", operation_id="listAlerts")
def list_alerts(
    session: SessionDep,
    user: UserDep,
    state: Literal["open", "resolved", "all"] = "open",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[AlertView]:
    """Newest first; only alerts in the user's area. ``open``: pending and firing."""
    query = select(AlertRow).order_by(AlertRow.started_at.desc(), AlertRow.id.desc())
    if state == "open":
        query = query.where(
            or_(AlertRow.state == AlertState.PENDING, AlertRow.state == AlertState.FIRING)
        )
    elif state == "resolved":
        query = query.where(AlertRow.state == AlertState.RESOLVED)
    rules = {r.id: r for r in session.scalars(select(RuleRow))}
    names = {c.id: c.name for c in session.scalars(select(ChannelRow))}
    shown: list[AlertRow] = []
    # Resolved alerts are pruned (engine.RESOLVED_KEPT): the whole list stays small.
    for alert in session.scalars(query):
        if not _sees(alert, user):
            continue
        shown.append(alert)
        if len(shown) >= limit:
            break
    deliveries = _deliveries(session, shown, names) if user.allows(Role.ADMIN) else {}
    return [_alert_view(a, rules, deliveries.get(a.id, [])) for a in shown]


@router.post("/{alert_id}/acknowledge", operation_id="acknowledgeAlert")
def acknowledge_alert(
    alert_id: uuid.UUID, session: SessionDep, context: ContextDep, user: OperatorDep
) -> AlertView:
    """No more repeats of this alert; its resolution is still sent."""
    alert = session.get(AlertRow, alert_id)
    if alert is None or not _sees(alert, user):
        raise HTTPException(404, "No such alert")
    if alert.state is AlertState.RESOLVED:
        raise HTTPException(409, "This alert is resolved already")
    if alert.acknowledged_at is None:
        alert.acknowledged_at, alert.acknowledged_by = context.clock.now(), user.username
        _audit(session, context, user, AuditAction.ALERT_ACKNOWLEDGED, alert.title)
    rules = {r.id: r for r in session.scalars(select(RuleRow))}
    names = {c.id: c.name for c in session.scalars(select(ChannelRow))}
    deliveries = _deliveries(session, [alert], names) if user.allows(Role.ADMIN) else {}
    view = _alert_view(alert, rules, deliveries.get(alert.id, []))
    session.commit()
    return view


# --- silences ---


def _silence_view(row: SilenceRow, names: dict[uuid.UUID, str]) -> SilenceView:
    return SilenceView(
        id=row.id,
        zone=row.zone,
        resource_id=row.resource_id,
        resource_name=names.get(row.resource_id) if row.resource_id else None,
        reason=row.reason,
        starts_at=row.starts_at,
        ends_at=row.ends_at,
        created_by=row.created_by,
    )


def _silence_in_area(
    session: Session, user: CurrentUser, zone: str | None, resource_id: uuid.UUID | None
) -> bool:
    if user.everything:
        return True
    if zone is not None:
        return user.sees_zone(zone)
    visible = area.visible_ids(session, user) or set()
    return resource_id in visible


@router.get("/silences", operation_id="listSilences")
def list_silences(session: SessionDep, context: ContextDep, user: UserDep) -> list[SilenceView]:
    """Silences in force, in the user's area."""
    rows = [
        s
        for s in active_silences(session, context.clock.now())
        if _silence_in_area(session, user, s.zone, s.resource_id)
    ]
    ids = [s.resource_id for s in rows if s.resource_id]
    names = {
        r.id: r.name for r in session.scalars(select(ResourceRow).where(ResourceRow.id.in_(ids)))
    }
    return [_silence_view(s, names) for s in rows]


@router.post("/silences", operation_id="addSilence", status_code=status.HTTP_201_CREATED)
def add_silence(
    body: SilenceInput, session: SessionDep, context: ContextDep, user: OperatorDep
) -> SilenceView:
    """Mute a zone (with the zones inside it) or a resource for a while: alerts still
    show in the console, messages wait until it ends."""
    name: str | None = None
    if body.resource_id is not None:
        resource = session.get(ResourceRow, body.resource_id)
        hidden = not _silence_in_area(session, user, None, body.resource_id)
        if resource is None or resource.removed_at is not None or hidden:
            raise HTTPException(404, "No such resource")  # alike, hidden or missing
        name = resource.name
    elif not _silence_in_area(session, user, body.zone, None):
        raise HTTPException(403, area.OUTSIDE.capitalize())
    now = context.clock.now()
    row = SilenceRow(
        zone=body.zone,
        resource_id=body.resource_id,
        reason=body.reason,
        starts_at=now,
        ends_at=now + timedelta(minutes=body.minutes),
        created_by=user.username,
        area=None if user.zones is None else sorted(user.zones),
    )
    session.add(row)
    what = f"zone {body.zone}" if body.zone else f"resource {name}"
    _audit(
        session,
        context,
        user,
        AuditAction.SILENCE_CHANGED,
        f"silenced {what} for {body.minutes} min: {body.reason}",
    )
    session.flush()
    view = _silence_view(row, {body.resource_id: name} if body.resource_id and name else {})
    session.commit()
    _service(context).kick()
    return view


@router.delete(
    "/silences/{silence_id}", operation_id="endSilence", status_code=status.HTTP_204_NO_CONTENT
)
def end_silence(
    silence_id: uuid.UUID, session: SessionDep, context: ContextDep, user: OperatorDep
) -> None:
    row = session.get(SilenceRow, silence_id)
    if (
        row is None
        or row.ended_at is not None
        or not _silence_in_area(session, user, row.zone, row.resource_id)
    ):
        raise HTTPException(404, "No such silence")
    row.ended_at, row.ended_by = context.clock.now(), user.username
    what = f"zone {row.zone}" if row.zone else "a resource"
    _audit(session, context, user, AuditAction.SILENCE_CHANGED, f"silence of {what} ended")
    session.commit()
    _service(context).kick()


# --- channels (administrators) ---


def _channel_view(session: Session, row: ChannelRow) -> ChannelView:
    last = session.scalar(
        select(DeliveryRow)
        .where(DeliveryRow.channel_id == row.id, DeliveryRow.state != DeliveryState.QUEUED)
        .order_by(DeliveryRow.next_attempt_at.desc(), DeliveryRow.id.desc())
        .limit(1)
    )
    return ChannelView(
        id=row.id,
        name=row.name,
        kind=row.kind,
        enabled=row.enabled,
        settings=row.settings,
        secret_set=row.secret is not None,
        last_state=last.state if last else None,
        last_error=last.error if last else None,
        last_at=(last.sent_at or last.next_attempt_at) if last else None,
    )


def _checked(
    context: AppContext, body: ChannelInput, current: ChannelRow | None
) -> tuple[dict[str, Any], str | Literal[False] | None]:
    """Settings and the secret to store (False: keep the stored one)."""
    try:
        hosts = _service(context).webhook_hosts
        settings = ch.check_settings(body.kind, body.settings, hosts)
        secret: str | Literal[False] | None = False
        given = body.secret.get_secret_value() if body.secret is not None else None
        if given is not None and given.strip():
            secret = ch.check_secret(body.kind, given, settings, hosts)
        elif given is not None or current is None or current.secret is None:  # empty: remove
            if body.kind not in (ChannelKind.EMAIL, ChannelKind.NTFY):
                raise ValueError("this channel needs its webhook URL or token")
            secret = None
        moved = current is not None and any(
            settings.get(k) != current.settings.get(k)
            for k in ("host", "port", "tls", "username", "url")
        )
        if secret is False and moved and current is not None and current.secret is not None:
            # A stored password or token goes only to the server it was entered for.
            what = "password" if body.kind is ChannelKind.EMAIL else "token"
            raise ValueError(f"the server or user changed: enter the {what} again")
        if body.kind is ChannelKind.EMAIL and settings.get("tls") == "none":
            keeps = secret is False and current is not None and current.secret is not None
            if isinstance(secret, str) or keeps:
                raise ValueError("without TLS no password is sent: choose starttls or tls")
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    # A channel with an address of its own: not one the egress rules refuse (finding 1).
    if body.kind is ChannelKind.EMAIL:
        refuse_target(context.egress, "mail server", str(settings["host"]), int(settings["port"]))
    elif body.kind in (ChannelKind.NTFY, ChannelKind.GOTIFY) and (
        found := url_target(str(settings.get("url", "")))
    ):
        refuse_target(context.egress, f"{body.kind.value} server", *found)
    return settings, secret


@router.get("/channels", operation_id="listAlertChannels")
def list_channels(session: SessionDep, user: AdminDep) -> list[ChannelView]:
    rows = session.scalars(select(ChannelRow).order_by(func.lower(ChannelRow.name)))
    return [_channel_view(session, r) for r in rows]


@router.post("/channels", operation_id="addAlertChannel", status_code=status.HTTP_201_CREATED)
def add_channel(
    body: ChannelInput, session: SessionDep, context: ContextDep, user: AdminDep
) -> ChannelView:
    if session.scalar(select(ChannelRow).where(ChannelRow.name == body.name)):
        raise HTTPException(409, f"A channel {body.name!r} exists already")
    settings, secret = _checked(context, body, None)
    now = context.clock.now()
    row = ChannelRow(
        name=body.name,
        kind=body.kind,
        settings=settings,
        enabled=body.enabled,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    session.flush()
    if isinstance(secret, str):
        row.secret = context.vault.seal(secret_name(row.id), secret)
    _audit(
        session,
        context,
        user,
        AuditAction.ALERTS_CHANGED,
        f"channel added: {body.name} ({body.kind.value})",
    )
    view = _channel_view(session, row)
    session.commit()
    return view


@router.put("/channels/{channel_id}", operation_id="updateAlertChannel")
def update_channel(
    channel_id: uuid.UUID,
    body: ChannelInput,
    session: SessionDep,
    context: ContextDep,
    user: AdminDep,
) -> ChannelView:
    row = session.get(ChannelRow, channel_id)
    if row is None:
        raise HTTPException(404, "No such channel")
    if body.kind is not row.kind:
        raise HTTPException(409, "The kind of a channel cannot change; add a new one")
    if body.name != row.name and session.scalar(
        select(ChannelRow).where(ChannelRow.name == body.name)
    ):
        raise HTTPException(409, f"A channel {body.name!r} exists already")
    settings, secret = _checked(context, body, row)
    row.name, row.settings, row.enabled = body.name, settings, body.enabled
    row.updated_at = context.clock.now()
    if secret is not False:
        row.secret = None if secret is None else context.vault.seal(secret_name(row.id), secret)
    _audit(session, context, user, AuditAction.ALERTS_CHANGED, f"channel changed: {body.name}")
    view = _channel_view(session, row)
    session.commit()
    return view


@router.delete(
    "/channels/{channel_id}",
    operation_id="deleteAlertChannel",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_channel(
    channel_id: uuid.UUID, session: SessionDep, context: ContextDep, user: AdminDep
) -> None:
    row = session.get(ChannelRow, channel_id)
    if row is None:
        raise HTTPException(404, "No such channel")
    for rule in session.scalars(select(RuleRow)):
        if str(row.id) in rule.channel_ids:
            rule.channel_ids = [c for c in rule.channel_ids if c != str(row.id)]
    _audit(session, context, user, AuditAction.ALERTS_CHANGED, f"channel deleted: {row.name}")
    session.delete(row)
    session.commit()


@router.post("/channels/{channel_id}/test", operation_id="testAlertChannel")
async def test_channel(channel_id: uuid.UUID, context: ContextDep, user: AdminDep) -> TestResult:
    """Send a test message now and say whether it went out."""
    if (wait := context.throttle.attempt(f"alert-test|{channel_id}", TEST_LIMIT)) is not None:
        raise HTTPException(
            429, "Too many test messages; try again later", headers={"Retry-After": str(wait)}
        )
    error = await _service(context).test(channel_id)
    if error == "gone":
        raise HTTPException(404, "No such channel")
    with context.session_factory() as session:
        _audit(
            session,
            context,
            user,
            AuditAction.ALERTS_CHANGED,
            f"channel tested: {channel_id}, " + ("sent" if error is None else f"failed ({error})"),
        )
        session.commit()
    return TestResult(sent=error is None, error=error)


# --- rules (administrators) ---


def _rule_view(row: RuleRow) -> RuleView:
    return RuleView(
        id=row.id,
        name=row.name,
        enabled=row.enabled,
        trigger=row.trigger,
        scope=Scope.model_validate(row.scope or {}),
        channel_ids=[uuid.UUID(c) for c in row.channel_ids],
        delay_seconds=row.delay_seconds,
        repeat_minutes=row.repeat_minutes,
        notify_resolved=row.notify_resolved,
    )


def _check_rule(session: Session, body: RuleInput) -> None:
    if body.trigger is Trigger.SOURCE and body.scope.kind != "all":
        raise HTTPException(422, "A source rule covers all sources")
    if body.scope.kind != "all" and not body.scope.values:
        raise HTTPException(422, "Name at least one zone, resource or tag")
    if body.scope.kind == "resources":
        try:
            [uuid.UUID(v) for v in body.scope.values]
        except ValueError:
            raise HTTPException(422, "Resources are named by their id") from None
    known = {c for c in session.scalars(select(ChannelRow.id))}
    if any(c not in known for c in body.channel_ids):
        raise HTTPException(422, "No such channel")


@router.get("/rules", operation_id="listAlertRules")
def list_rules(session: SessionDep, user: AdminDep) -> list[RuleView]:
    return [
        _rule_view(r) for r in session.scalars(select(RuleRow).order_by(func.lower(RuleRow.name)))
    ]


@router.post("/rules", operation_id="addAlertRule", status_code=status.HTTP_201_CREATED)
def add_rule(body: RuleInput, session: SessionDep, context: ContextDep, user: AdminDep) -> RuleView:
    if session.scalar(select(RuleRow).where(RuleRow.name == body.name)):
        raise HTTPException(409, f"A rule {body.name!r} exists already")
    _check_rule(session, body)
    now = context.clock.now()
    row = RuleRow(
        name=body.name,
        enabled=body.enabled,
        trigger=body.trigger,
        scope=body.scope.model_dump(),
        channel_ids=[str(c) for c in dict.fromkeys(body.channel_ids)],
        delay_seconds=body.delay_seconds,
        repeat_minutes=body.repeat_minutes,
        notify_resolved=body.notify_resolved,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    session.flush()
    _audit(
        session,
        context,
        user,
        AuditAction.ALERTS_CHANGED,
        f"rule added: {body.name} ({body.trigger.value})",
    )
    view = _rule_view(row)
    session.commit()
    _service(context).kick()
    return view


@router.put("/rules/{rule_id}", operation_id="updateAlertRule")
def update_rule(
    rule_id: uuid.UUID, body: RuleInput, session: SessionDep, context: ContextDep, user: AdminDep
) -> RuleView:
    row = session.get(RuleRow, rule_id)
    if row is None:
        raise HTTPException(404, "No such rule")
    if body.name != row.name and session.scalar(select(RuleRow).where(RuleRow.name == body.name)):
        raise HTTPException(409, f"A rule {body.name!r} exists already")
    _check_rule(session, body)
    row.name, row.enabled, row.trigger = body.name, body.enabled, body.trigger
    row.scope = body.scope.model_dump()
    row.channel_ids = [str(c) for c in dict.fromkeys(body.channel_ids)]
    row.delay_seconds, row.repeat_minutes = body.delay_seconds, body.repeat_minutes
    row.notify_resolved = body.notify_resolved
    row.updated_at = context.clock.now()
    _audit(session, context, user, AuditAction.ALERTS_CHANGED, f"rule changed: {body.name}")
    view = _rule_view(row)
    session.commit()
    _service(context).kick()
    return view


@router.delete(
    "/rules/{rule_id}", operation_id="deleteAlertRule", status_code=status.HTTP_204_NO_CONTENT
)
def delete_rule(
    rule_id: uuid.UUID, session: SessionDep, context: ContextDep, user: AdminDep
) -> None:
    row = session.get(RuleRow, rule_id)
    if row is None:
        raise HTTPException(404, "No such rule")
    _audit(session, context, user, AuditAction.ALERTS_CHANGED, f"rule deleted: {row.name}")
    session.delete(row)
    session.commit()
