"""Push notifications of new incidents to browsers (ADR 0034): each subscription gets
the incidents its account may see, with the title as that account may read it."""

import asyncio
import contextlib
import json
import logging
import uuid
from collections.abc import Callable
from datetime import datetime

import httpx2 as httpx
from sqlalchemy import Select, delete, select
from sqlalchemy.orm import Session

from nexus3d.auth.models import SessionRow, UserRow
from nexus3d.db import SessionFactory, transaction
from nexus3d.domain import IncidentState, Status
from nexus3d.domain.clock import Clock
from nexus3d.incidents.models import IncidentMemberRow, IncidentRow
from nexus3d.incidents.queries import titles_for
from nexus3d.inventory.models import ResourceRow
from nexus3d.preferences import store
from nexus3d.push.models import PushSubscriptionRow
from nexus3d.push.webpush import PushError, Vapid, check_keys, encrypt
from nexus3d.vault import Vault

log = logging.getLogger(__name__)

VAPID_ROW = store.PUSH_KEY
MAX_PER_ROUND = 10
"""New incidents announced per evaluation at most (a flood is one look at the console)."""
TIMEOUT_SECONDS = 10.0
_RANK = {Status.UNKNOWN: 1, Status.DEGRADED: 2, Status.DOWN: 3}
TTL_SECONDS = 24 * 3600

Scope = Callable[[Session, UserRow], frozenset[str] | None]


def live_sessions(now: datetime) -> Select[uuid.UUID]:
    """Ids of finished sign-ins that have not ended: a browser's subscription holds only
    while the sign-in that made it does (ADR 0034). Ended on a lost device, by a new
    password, by an administrator or by expiry, its incidents stop too."""
    return select(SessionRow.id).where(
        SessionRow.expires_at > now, SessionRow.pending_mfa.is_(False)
    )


def vapid(session: Session, vault: Vault, now: datetime) -> Vapid:
    """The console's VAPID key, made on first use and kept sealed (ADR 0022)."""
    row = store.get_sealed(session, vault, VAPID_ROW)
    if row is not None:
        try:
            return Vapid.from_pem(row)
        except (PushError, ValueError):
            log.warning("the push key could not be read; a new one is made")
    key = Vapid.generate()
    store.put_sealed(session, vault, VAPID_ROW, key.pem(), now)
    return key


class PushService:
    def __init__(
        self,
        factory: SessionFactory,
        clock: Clock,
        vault: Vault,
        scope: Scope,
        *,
        subject: str,
        http: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._factory = factory
        self._clock = clock
        self._vault = vault
        self._scope = scope
        self._subject = subject
        self._http = http or (
            lambda: httpx.AsyncClient(timeout=TIMEOUT_SECONDS, follow_redirects=False)
        )
        self._seen: dict[uuid.UUID, int] | None = None
        """Open incidents and how bad they were at the last look."""
        self._wake = asyncio.Event()

    def kick(self) -> None:
        self._wake.set()

    def public_key(self) -> str:
        with transaction(self._factory) as session:
            return vapid(session, self._vault, self._clock.now()).public

    def _messages(self) -> list[tuple[PushSubscriptionRow, dict[str, str]]]:
        """For each subscription, the new incidents its account sees."""
        with self._factory() as session:
            now_open = {
                i: _RANK.get(severity, 0)
                for i, severity in session.execute(
                    select(IncidentRow.id, IncidentRow.severity).where(
                        IncidentRow.state == IncidentState.OPEN
                    )
                )
            }
            if self._seen is None:  # what was open at start is not news
                self._seen = now_open
                return []
            # New incidents, and open ones that got worse (an outage joining one).
            fresh = sorted(i for i, rank in now_open.items() if rank > self._seen.get(i, -1))[
                :MAX_PER_ROUND
            ]
            self._seen = now_open
            if not fresh:
                return []
            incidents = {
                i.id: i
                for i in session.scalars(select(IncidentRow).where(IncidentRow.id.in_(fresh)))
            }
            members: dict[uuid.UUID, set[uuid.UUID]] = {i: set() for i in fresh}
            for m in session.scalars(
                select(IncidentMemberRow).where(IncidentMemberRow.incident_id.in_(fresh))
            ):
                members[m.incident_id].add(m.resource_id)
            out: list[tuple[PushSubscriptionRow, dict[str, str]]] = []
            live = live_sessions(self._clock.now())
            for sub in session.scalars(
                select(PushSubscriptionRow).where(PushSubscriptionRow.session_id.in_(live))
            ):
                user = session.get(UserRow, sub.user_id)
                if user is None or user.disabled_at is not None:
                    continue
                zones = self._scope(session, user)
                visible: set[uuid.UUID] | None = None
                if zones is not None:
                    visible = set(session.scalars(select(ResourceRow.id).where(
                        ResourceRow.removed_at.is_(None), ResourceRow.zone.in_(zones)
                    )))  # fmt: skip
                for incident_id in fresh:
                    if visible is not None and not (members[incident_id] & visible):
                        continue
                    incident = incidents[incident_id]
                    title: str | None = incident.title
                    if visible is not None:
                        # As this account may read it: a hidden origin is not named.
                        title = titles_for(session, {incident_id}, visible).get(incident_id)
                    if title is None:
                        continue
                    severity = incident.severity.value
                    out.append((sub, {
                        "title": f"Nexus3d: {title}"[:200],
                        "body": severity + (" (simulated)" if incident.simulated else ""),
                        "url": f"/#/incident/{incident_id}",
                        "tag": str(incident_id),
                    }))  # fmt: skip
            session.expunge_all()
            return out

    async def send(self, sub: PushSubscriptionRow, message: dict[str, str]) -> str:
        """Send one message; "sent", "gone" (the subscription was removed) or a code."""
        with transaction(self._factory) as session:
            key = vapid(session, self._vault, self._clock.now())
        try:
            public, secret = check_keys(sub.p256dh, sub.auth)
            body = encrypt(json.dumps(message).encode(), public, secret)
        except PushError:
            return "invalid_keys"
        headers = {
            "Authorization": key.header(sub.endpoint, self._subject),
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": str(TTL_SECONDS),
            "Urgency": "high",
        }
        try:
            async with self._http() as http:
                response = await http.post(sub.endpoint, content=body, headers=headers)
        except httpx.HTTPError:
            return "unreachable"
        if response.status_code in (404, 410):  # the browser unsubscribed
            await asyncio.to_thread(self._forget, sub.endpoint)
            return "gone"
        return "sent" if 200 <= response.status_code < 300 else f"http_{response.status_code}"

    def _forget(self, endpoint: str) -> None:
        with transaction(self._factory) as session:
            session.execute(
                delete(PushSubscriptionRow).where(PushSubscriptionRow.endpoint == endpoint)
            )

    async def tick(self) -> int:
        messages = await asyncio.to_thread(self._messages)
        sent = 0
        for sub, message in messages:
            if await self.send(sub, message) == "sent":
                sent += 1
        return sent

    async def run_forever(self, interval: float) -> None:
        while True:
            try:
                await self.tick()
            except Exception:
                log.exception("sending push notifications failed")
            self._wake.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), timeout=interval)
