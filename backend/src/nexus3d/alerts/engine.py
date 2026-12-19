"""Evaluating the rules on stored data (ADR 0023): one alert per rule and incident,
source or certificate; delay against flapping, repeats, worse and resolved messages;
silences. Messages are queued as deliveries in the same transaction and sent by the
service afterwards."""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from nexus3d.alerts.models import (
    AlertRow,
    AlertState,
    ChannelRow,
    DeliveryRow,
    DeliveryState,
    MessageKind,
    RuleRow,
    SilenceRow,
    Trigger,
)
from nexus3d.domain import IncidentState, MemberRole, ResourceType, Status
from nexus3d.incidents.detection import FAILING, OBSERVER
from nexus3d.incidents.models import IncidentMemberRow, IncidentRow
from nexus3d.inventory.models import ResourceRow, SourceRow
from nexus3d.inventory.queries import current_state, merges

_SEVERITY = {
    Status.NONE: 0,
    Status.MISCONFIGURED: 0,
    Status.HEALTHY: 0,
    Status.UNKNOWN: 1,
    Status.DEGRADED: 2,
    Status.DOWN: 3,
}
MAX_SILENCE = timedelta(days=7)


@dataclass(frozen=True, slots=True)
class Condition:
    """Something a rule fires on, as it is now."""

    title: str
    severity: Status
    zones: list[str] | None
    resource_ids: list[str]
    subject_ids: list[str]
    """What a silence is matched against: the suspected origin of an incident (or its
    failing members), the certificate."""
    simulated: bool = False


@dataclass(slots=True)
class Inventory:
    """What every rule looks at, loaded once per evaluation."""

    resources: dict[uuid.UUID, ResourceRow]
    parents: dict[str, str | None]
    statuses: dict[uuid.UUID, Status] = field(default_factory=dict)


def expand(zones: Iterable[str], parents: dict[str, str | None]) -> set[str]:
    """Zones and the zones inside them (ADR 0017)."""
    out = set(zones)
    grew = True
    while grew:
        grew = False
        for child, parent in parents.items():
            if parent in out and child not in out:
                out.add(child)
                grew = True
    return out


class Scope:
    def __init__(self, raw: dict[str, object], parents: dict[str, str | None]) -> None:
        self.kind = str(raw.get("kind", "all"))
        values = raw.get("values") or []
        self.values = {str(v) for v in values} if isinstance(values, list) else set()
        if self.kind == "zones":
            self.values = expand(self.values, parents)

    def covers(self, r: ResourceRow) -> bool:
        if self.kind == "all":
            return True
        if self.kind == "zones":
            return r.zone is not None and r.zone in self.values
        if self.kind == "resources":
            return str(r.id) in self.values
        if self.kind == "tags":
            return bool(self.values & set(r.tags or []))
        return False


def _zones_of(rows: Iterable[ResourceRow]) -> list[str] | None:
    zones: set[str] = set()
    for r in rows:
        if r.zone is None:
            return None
        zones.add(r.zone)
    return sorted(zones)


def incident_conditions(session: Session, scope: Scope, inv: Inventory) -> dict[str, Condition]:
    out: dict[str, Condition] = {}
    incidents = session.scalars(select(IncidentRow).where(IncidentRow.state == IncidentState.OPEN))
    for incident in incidents:
        members = list(
            session.scalars(
                select(IncidentMemberRow).where(IncidentMemberRow.incident_id == incident.id)
            )
        )
        rows = [inv.resources[m.resource_id] for m in members if m.resource_id in inv.resources]
        if incident.cause == OBSERVER:
            # One message for Nexus3d cut off, not one per resource it could not check
            # (ADR 0029 addendum); for every rule that covers one of them.
            if any(scope.covers(r) for r in rows):
                out[f"incident:{incident.id}"] = Condition(
                    title=incident.title,
                    severity=incident.severity,
                    zones=None,
                    resource_ids=sorted(str(r.id) for r in rows),
                    subject_ids=[],
                )
            continue
        failing = [m for m in members if m.status in FAILING]
        failing_rows = [
            inv.resources[m.resource_id] for m in failing if m.resource_id in inv.resources
        ]
        if not failing_rows or not any(scope.covers(r) for r in failing_rows):
            continue
        origin = [str(m.resource_id) for m in members if m.role is MemberRole.SUSPECTED_ORIGIN]
        out[f"incident:{incident.id}"] = Condition(
            title=incident.title,
            severity=incident.severity,
            zones=_zones_of(rows),
            resource_ids=sorted(str(r.id) for r in rows),
            subject_ids=origin or sorted(str(r.id) for r in failing_rows),
            simulated=incident.simulated,
        )
    return out


def source_conditions(session: Session, stalled_for: float | None = None) -> dict[str, Condition]:
    """Sources that cannot be read; and the console itself when its reading of every
    source has stalled for ``stalled_for`` seconds."""
    out: dict[str, Condition] = {}
    if stalled_for is not None:
        out["console:sync"] = Condition(
            title=f"Nexus3d has not read its sources for {int(stalled_for // 60)} minutes",
            severity=Status.DOWN,
            zones=None,
            resource_ids=[],
            subject_ids=[],
        )
    cut_off = session.scalars(
        select(IncidentRow.id).where(
            IncidentRow.state == IncidentState.OPEN, IncidentRow.cause == OBSERVER
        )
    ).first()
    if cut_off is not None:
        return out  # the sources cannot be read because Nexus3d is cut off: told once
    for source in session.scalars(select(SourceRow).where(SourceRow.last_sync_error.is_not(None))):
        code = (source.last_sync_error or "").split(":", 1)[0][:40]
        out[f"source:{source.id}"] = Condition(
            title=f"Source {source.name} cannot be read ({code})",
            severity=Status.DOWN,
            zones=None,
            resource_ids=[],
            subject_ids=[],
        )
    return out


def certificate_conditions(scope: Scope, inv: Inventory) -> dict[str, Condition]:
    out: dict[str, Condition] = {}
    for r in inv.resources.values():
        if r.type is not ResourceType.CERTIFICATE or not scope.covers(r):
            continue
        status = inv.statuses.get(r.id, Status.UNKNOWN)
        if status not in (Status.DEGRADED, Status.DOWN):
            continue
        what = "has expired" if status is Status.DOWN else "expires soon"
        out[f"certificate:{r.id}"] = Condition(
            title=f"{r.name} {what}",
            severity=status,
            zones=_zones_of([r]),
            resource_ids=[str(r.id)],
            subject_ids=[str(r.id)],
        )
    return out


def active_silences(session: Session, now: datetime) -> list[SilenceRow]:
    return list(
        session.scalars(
            select(SilenceRow).where(
                SilenceRow.starts_at <= now,
                SilenceRow.ends_at > now,
                SilenceRow.ended_at.is_(None),
            )
        )
    )


def silenced(condition: Condition, silences: list[SilenceRow], inv: Inventory) -> bool:
    """A silence mutes an alert when it covers the alert's subject (the suspected origin,
    the certificate) and the alert lies wholly within the area of whoever set the
    silence: an operator cannot mute what reaches beyond its zones (ADR 0020)."""
    if not condition.subject_ids:
        return False
    for silence in silences:
        if silence.area is not None and (
            condition.zones is None or not set(condition.zones) <= expand(silence.area, inv.parents)
        ):
            continue
        zones = expand({silence.zone}, inv.parents) if silence.zone else set()
        for rid in condition.subject_ids:
            row = inv.resources.get(uuid.UUID(rid))
            if rid == str(silence.resource_id) or (row is not None and row.zone in zones):
                return True
    return False


@dataclass(slots=True)
class Outcome:
    queued: int = 0
    opened: int = 0
    fired: int = 0
    resolved: int = 0

    @property
    def changed(self) -> bool:
        """An alert opened, started firing or ended: what the console shows changed."""
        return bool(self.opened or self.fired or self.resolved)


def evaluate(
    session: Session,
    now: datetime,
    parents: dict[str, str | None],
    stalled_for: float | None = None,
) -> Outcome:
    """Bring every alert in line with what holds now; queue the messages that are due.
    ``stalled_for``: seconds the sync loop has stalled, if it has."""
    outcome = Outcome()
    parts = merges(session).into  # shown as another resource: never alerted on its own
    resources = {
        r.id: r
        for r in session.scalars(select(ResourceRow).where(ResourceRow.removed_at.is_(None)))
        if r.id not in parts
    }
    inv = Inventory(resources=resources, parents=parents)
    rules = list(session.scalars(select(RuleRow)))
    if any(r.enabled and r.trigger is Trigger.CERTIFICATE for r in rules):
        inv.statuses = {rid: s.status for rid, s in current_state(session, now).items()}
    channels = {
        c.id: c for c in session.scalars(select(ChannelRow).where(ChannelRow.enabled.is_(True)))
    }
    silences = active_silences(session, now)
    for rule in rules:
        open_alerts = {
            a.key: a
            for a in session.scalars(
                select(AlertRow).where(
                    AlertRow.rule_id == rule.id,
                    or_(AlertRow.state == AlertState.PENDING, AlertRow.state == AlertState.FIRING),
                )
            )
        }
        if not rule.enabled:
            for alert in open_alerts.values():
                _close(session, alert, now)
            continue
        scope = Scope(rule.scope or {}, parents)
        if rule.trigger is Trigger.INCIDENT:
            conditions = incident_conditions(session, scope, inv)
        elif rule.trigger is Trigger.SOURCE:
            conditions = source_conditions(session, stalled_for)
        else:
            conditions = certificate_conditions(scope, inv)
        targets = [channels[uuid.UUID(c)] for c in rule.channel_ids if _known(c, channels)]

        def queue(alert: AlertRow, kind: MessageKind, targets: list[ChannelRow] = targets) -> None:
            if kind is not MessageKind.FIRING:
                # Worse, repeats and the resolution only where the alert itself went.
                alerted = _alerted(session, alert)
                targets = [c for c in targets if c.id in alerted]
            for channel in targets:
                session.add(
                    DeliveryRow(
                        alert_id=alert.id,
                        channel_id=channel.id,
                        kind=kind,
                        state=DeliveryState.QUEUED,
                        attempts=0,
                        created_at=now,
                        next_attempt_at=now,
                    )
                )
                outcome.queued += 1

        for key, condition in conditions.items():
            found = open_alerts.get(key)
            if found is not None:
                alert = found
            else:
                alert = AlertRow(
                    rule_id=rule.id,
                    key=key,
                    state=AlertState.PENDING,
                    title=condition.title[:255],
                    severity=condition.severity,
                    zones=condition.zones,
                    resource_ids=condition.resource_ids,
                    simulated=condition.simulated,
                    started_at=now,
                    silenced=False,
                    notified=False,
                )
                session.add(alert)
                session.flush()
                outcome.opened += 1
            worse = _SEVERITY[condition.severity] > _SEVERITY[alert.severity]
            alert.title = condition.title[:255]
            alert.zones = condition.zones
            alert.resource_ids = condition.resource_ids
            alert.simulated = alert.simulated or condition.simulated
            quiet = silenced(condition, silences, inv)
            alert.silenced = quiet
            if worse and (not quiet or not alert.notified):
                # While silenced after its message, the worse state waits for its own.
                alert.severity = condition.severity
            if alert.state is AlertState.PENDING:
                if now - alert.started_at < timedelta(seconds=rule.delay_seconds):
                    continue
                alert.state = AlertState.FIRING
                alert.fired_at = now
                outcome.fired += 1
            if quiet:
                continue
            if not alert.notified:
                queue(alert, MessageKind.FIRING)
                alert.notified, alert.last_sent_at = True, now
            elif worse:
                queue(alert, MessageKind.WORSE)
                alert.last_sent_at = now
            elif (
                rule.repeat_minutes > 0
                and alert.acknowledged_at is None
                and alert.last_sent_at is not None
                and now - alert.last_sent_at >= timedelta(minutes=rule.repeat_minutes)
            ):
                queue(alert, MessageKind.REPEAT)
                alert.last_sent_at = now

        for key, alert in open_alerts.items():
            if key in conditions:
                continue
            send = alert.state is AlertState.FIRING and alert.notified and rule.notify_resolved
            _close(session, alert, now)
            if send:
                queue(alert, MessageKind.RESOLVED)
            outcome.resolved += 1
    prune(session)
    return outcome


RESOLVED_KEPT = 500
TESTS_KEPT = 100


def prune(session: Session) -> None:
    """The newest resolved alerts (their deliveries go with them) and test messages
    are kept; older ones are deleted, as incidents are."""
    old = select(AlertRow.id).where(AlertRow.state == AlertState.RESOLVED)
    stale = list(session.scalars(old.order_by(AlertRow.resolved_at.desc()).offset(RESOLVED_KEPT)))
    if stale:
        session.execute(delete(AlertRow).where(AlertRow.id.in_(stale)))
    tests = select(DeliveryRow.id).where(DeliveryRow.alert_id.is_(None))
    stale = list(session.scalars(tests.order_by(DeliveryRow.id.desc()).offset(TESTS_KEPT)))
    if stale:
        session.execute(delete(DeliveryRow).where(DeliveryRow.id.in_(stale)))


def _alerted(session: Session, alert: AlertRow) -> set[uuid.UUID]:
    """Channels the firing message went to (or is on its way to)."""
    return {
        c
        for c in session.scalars(
            select(DeliveryRow.channel_id).where(
                DeliveryRow.alert_id == alert.id,
                DeliveryRow.kind == MessageKind.FIRING,
                DeliveryRow.state != DeliveryState.FAILED,
            )
        )
        if c is not None
    }


def _known(channel_id: str, channels: dict[uuid.UUID, ChannelRow]) -> bool:
    try:
        return uuid.UUID(channel_id) in channels
    except ValueError:
        return False


def _close(session: Session, alert: AlertRow, now: datetime) -> None:
    """A pending alert that never fired is dropped (it was a flap); a firing one is
    resolved."""
    if alert.state is AlertState.PENDING:
        session.delete(alert)
        return
    alert.state = AlertState.RESOLVED
    alert.resolved_at = now
