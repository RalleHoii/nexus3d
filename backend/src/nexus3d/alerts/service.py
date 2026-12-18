"""Running the alerts (ADR 0023): evaluate after every sync and on a timer, then send
what is queued. One process sends; each delivery is tried three times with back-off
and its outcome stored as a code."""

import asyncio
import contextlib
import logging
import uuid
from collections.abc import Callable, Collection
from datetime import timedelta

import httpx2 as httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus3d.alerts import channels as ch
from nexus3d.alerts.engine import Outcome, evaluate
from nexus3d.alerts.models import (
    AlertRow,
    ChannelKind,
    ChannelRow,
    DeliveryRow,
    DeliveryState,
    MessageKind,
    RuleRow,
)
from nexus3d.db import SessionFactory, transaction
from nexus3d.domain.clock import Clock
from nexus3d.domain.egress import EgressGuard
from nexus3d.net import guarded_client
from nexus3d.vault import Vault

log = logging.getLogger(__name__)

ATTEMPTS = 3
BACKOFF = timedelta(seconds=30)
BATCH = 50


def secret_name(channel_id: uuid.UUID) -> str:
    """Where a channel's secret is sealed (bound as associated data)."""
    return f"alert-channel:{channel_id}"


def reseal_channels(session: Session, vault: Vault) -> int:
    """Channel secrets sealed with the current key (ADR 0022 rotation)."""
    count = 0
    for channel in session.scalars(select(ChannelRow).where(ChannelRow.secret.is_not(None))):
        if channel.secret and (sealed := vault.reseal(secret_name(channel.id), channel.secret)):
            channel.secret = sealed
            count += 1
    return count


class AlertService:
    def __init__(
        self,
        factory: SessionFactory,
        clock: Clock,
        vault: Vault,
        *,
        parents: Callable[[Session], dict[str, str | None]] = lambda _: {},
        webhook_hosts: Collection[str] = (),
        http: Callable[[], httpx.AsyncClient] | None = None,
        stalled: Callable[[], float | None] = lambda: None,
        public_url: str | None = None,
        guard: EgressGuard | None = None,
        on_change: Callable[[], None] = lambda: None,
    ) -> None:
        """``parents``: zone -> parent zone, as the console's settings declare them;
        ``stalled``: seconds the sync loop has stalled, or None; ``on_change``: called
        on the event loop when an alert opened, started firing or ended, so open
        consoles fetch the alerts again instead of waiting for their next poll."""
        self._on_change = on_change
        self._public_url = public_url
        self._parents = parents
        self._stalled = stalled
        self._factory = factory
        self._clock = clock
        self._vault = vault
        self.webhook_hosts = frozenset(h.lower() for h in webhook_hosts)
        self._guard = guard
        self._http = http or (
            lambda: guarded_client(guard, follow_redirects=False, trust_env=guard is None)
        )
        self._lock = asyncio.Lock()
        self._wake = asyncio.Event()

    def kick(self) -> None:
        """Evaluate soon (after a sync, a silence or a rule changed)."""
        self._wake.set()

    async def tick(self) -> None:
        """Evaluate the rules, then send what is due. Never raises."""
        async with self._lock:
            try:
                if (await asyncio.to_thread(self._evaluate)).changed:
                    self._on_change()
            except Exception:
                log.exception("alert evaluation failed")
            try:
                await self._deliver()
            except Exception:
                log.exception("alert delivery failed")

    async def run_forever(self, interval: float) -> None:
        while True:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), interval)
            self._wake.clear()
            await self.tick()

    def _evaluate(self) -> Outcome:
        with transaction(self._factory) as session:
            return evaluate(session, self._clock.now(), self._parents(session), self._stalled())

    def _due(self) -> list[uuid.UUID]:
        with self._factory() as session:
            return list(
                session.scalars(
                    select(DeliveryRow.id)
                    .where(
                        DeliveryRow.state == DeliveryState.QUEUED,
                        DeliveryRow.next_attempt_at <= self._clock.now(),
                    )
                    .order_by(DeliveryRow.created_at)
                    .limit(BATCH)
                )
            )

    async def _deliver(self) -> None:
        due = await asyncio.to_thread(self._due)
        if not due:
            return
        async with self._http() as http:
            for delivery_id in due:
                job = await asyncio.to_thread(self._prepare, delivery_id)
                if job is None:
                    continue
                kind, settings, secret, message = job
                code: str | None = None
                try:
                    await ch.send(kind, settings, secret, message, http, self._guard)
                except ch.DeliveryError as exc:
                    code = exc.code
                except Exception:  # a channel must not stop the others
                    log.exception("sending an alert failed")
                    code = "error"
                await asyncio.to_thread(self._record, delivery_id, code)

    def _prepare(
        self, delivery_id: uuid.UUID
    ) -> tuple[ChannelKind, dict[str, object], str | None, ch.Message] | None:
        with transaction(self._factory) as session:
            delivery = session.get(DeliveryRow, delivery_id)
            if delivery is None or delivery.state is not DeliveryState.QUEUED:
                return None
            channel = session.get(ChannelRow, delivery.channel_id) if delivery.channel_id else None
            alert = session.get(AlertRow, delivery.alert_id) if delivery.alert_id else None
            rule = session.get(RuleRow, alert.rule_id) if alert else None
            if channel is None or alert is None or rule is None or not channel.enabled:
                delivery.state, delivery.error = DeliveryState.FAILED, "gone"
                return None
            earlier = session.scalar(
                select(DeliveryRow.id).where(
                    DeliveryRow.alert_id == delivery.alert_id,
                    DeliveryRow.channel_id == delivery.channel_id,
                    DeliveryRow.state == DeliveryState.QUEUED,
                    DeliveryRow.id < delivery.id,
                )
            )
            if earlier is not None:
                return None  # in order: a resolution never overtakes its alert
            if delivery.kind is not MessageKind.FIRING and not session.scalar(
                select(DeliveryRow.id).where(
                    DeliveryRow.alert_id == delivery.alert_id,
                    DeliveryRow.channel_id == delivery.channel_id,
                    DeliveryRow.kind == MessageKind.FIRING,
                    DeliveryRow.state == DeliveryState.SENT,
                )
            ):
                # The alert itself never reached this channel: no follow-up alone.
                delivery.state, delivery.error = DeliveryState.FAILED, "not_alerted"
                return None
            secret = self._secret(channel)
            message = ch.compose(
                delivery.kind,
                rule=rule.name,
                title=alert.title,
                status=alert.severity.value,
                zones=alert.zones,
                since=alert.fired_at or alert.started_at,
                simulated=alert.simulated,
                link=ch.link(self._public_url, alert.key),
            )
            return channel.kind, dict(channel.settings), secret, message

    def _secret(self, channel: ChannelRow) -> str | None:
        if channel.secret is None:
            return None
        return self._vault.open(secret_name(channel.id), channel.secret)

    def _record(self, delivery_id: uuid.UUID, code: str | None) -> None:
        with transaction(self._factory) as session:
            delivery = session.get(DeliveryRow, delivery_id)
            if delivery is None:
                return
            now = self._clock.now()
            delivery.attempts += 1
            if code is None:
                delivery.state, delivery.sent_at, delivery.error = DeliveryState.SENT, now, None
            elif delivery.attempts >= ATTEMPTS:
                delivery.state, delivery.error = DeliveryState.FAILED, code
            else:
                delivery.error = code
                delivery.next_attempt_at = now + BACKOFF * 2 ** (delivery.attempts - 1)

    async def test(self, channel_id: uuid.UUID) -> str | None:
        """Send a test message now; the error code, or None when it went out."""

        def prepare() -> tuple[ChannelKind, dict[str, object], str | None] | None:
            with self._factory() as session:
                channel = session.get(ChannelRow, channel_id)
                if channel is None:
                    return None
                return channel.kind, dict(channel.settings), self._secret(channel)

        found = await asyncio.to_thread(prepare)
        if found is None:
            return "gone"
        kind, settings, secret = found
        message = ch.compose(
            MessageKind.TEST,
            rule="Test message",
            title="Nexus3d can reach this channel",
            status="",
            zones=None,
            since=None,
            simulated=False,
        )
        code: str | None = None
        async with self._http() as http:
            try:
                await ch.send(kind, settings, secret, message, http, self._guard)
            except ch.DeliveryError as exc:
                code = exc.code
            except Exception:  # an answer for the administrator, not a 500
                log.exception("sending a test message failed")
                code = "error"

        def record() -> None:
            with transaction(self._factory) as session:
                now = self._clock.now()
                session.add(
                    DeliveryRow(
                        alert_id=None,
                        channel_id=channel_id,
                        kind=MessageKind.TEST,
                        state=DeliveryState.SENT if code is None else DeliveryState.FAILED,
                        attempts=1,
                        error=code,
                        created_at=now,
                        next_attempt_at=now,
                        sent_at=now if code is None else None,
                    )
                )

        await asyncio.to_thread(record)
        return code
