"""Probe connector: checks endpoints the operator declared (HTTP, DNS, TLS). The
HTTP and TCP checks are also used for resources declared by hand (``manual.py``).

Read-only by construction: it sends ``GET`` requests and opens TLS handshakes, and
nothing else. It never follows redirects, never reads response bodies beyond the
status line and headers, and only contacts the URLs from the configuration (they
are never taken from tool arguments, ADR 0004).
"""

import asyncio
import ipaddress
import socket
import ssl
import time
from collections import deque
from collections.abc import Awaitable, Callable, Coroutine, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, ClassVar
from urllib.parse import urlsplit

import httpx2

from nexus3d.connectors.base import (
    Connector,
    InventorySnapshot,
    RelationRecord,
    ResourceRecord,
    StatusObservation,
)
from nexus3d.connectors.tls import tls_failure
from nexus3d.domain import Capability, CheckRecord, RelationType, ResourceType, Status
from nexus3d.domain.clock import Clock
from nexus3d.domain.egress import EgressGuard, EgressRefused
from nexus3d.net import guarded_client, open_connection

USER_AGENT = "Nexus3d-probe (read-only)"
TIMEOUT_SECONDS = 8.0
"""Per check, for the whole check (connect, TLS, headers)."""
SYNC_BUDGET_SECONDS = 45.0
"""All checks of one sync; below the 60 s sync limit, so partial results are kept."""
SLOW_SECONDS = 3.0
CERT_WARNING_DAYS = 14
MAX_PARALLEL = 32
"""With 500 endpoints (up to 3 checks each) a sync still ends in about a minute."""


CONFIRM_AFTER = 2
"""Failed rounds in a row before a check counts as down (ADR 0029 addendum)."""
RETRY_SECONDS = 3.0
"""A failed check is tried once more after this long; only both failing is a failure."""
QUICK_FAILURE = 2.0
"""Seconds: a failure faster than this (refused, reset) gets its second try after the
pause, with the full time limit."""
SHORT_RETRY_SECONDS = 3.0
"""A failure that waited out its time limit gets a second try at once with this short
limit (finding 2 of 2026-11-05: time-outs cause most false alarms), paid from the
round's budget: a full second try held up the round, and every settings change behind
it, for the whole limit again (CI, 2026-11-05)."""
RETRY_BUDGET_SECONDS = 15.0
"""Seconds of short second tries per round of one source: many dead targets cannot
stretch a round. Without budget left, a failure is confirmed by one more failed round."""
HISTORY = 10
"""Checks kept per resource for its details (memory only)."""


class Confirmations:
    """A check is down only when it fails ``confirm_after`` rounds in a row, each round
    with one more try a few seconds later (homelab feedback: a website was "down" for
    30 s, with an incident). Until then it is reported as degraded and *unconfirmed*:
    shown, but no incident, alert or history. Keeps the last checks for the details."""

    def __init__(
        self, confirm_after: int = CONFIRM_AFTER, retry_seconds: float | None = None
    ) -> None:
        """``retry_seconds``: None for ``RETRY_SECONDS``; below 0, no second try."""
        self.confirm_after = max(1, confirm_after)
        self._retry = retry_seconds
        self._failures: dict[tuple[str, str], int] = {}
        self._history: dict[str, deque[CheckRecord]] = {}
        self._budget = RETRY_BUDGET_SECONDS

    def start_round(self) -> None:
        """A new round of checks: the budget for short second tries is full again."""
        self._budget = RETRY_BUDGET_SECONDS

    def _afford(self, seconds: float) -> bool:
        if self._budget < seconds:
            return False
        self._budget -= seconds
        return True

    @property
    def retry_seconds(self) -> float:
        return RETRY_SECONDS if self._retry is None else self._retry

    async def check(
        self,
        external_id: str,
        signal: str,
        attempt: Callable[[float | None], Awaitable[tuple[Status, str]]],
        now: Callable[[], datetime],
        confirm_after: int | None = None,
    ) -> tuple[Status, str, bool]:
        """Status, detail and whether the failure is unconfirmed. ``attempt`` takes a
        time limit (None: its own). The second try runs only when this failure would
        confirm "down" (a first failure is unconfirmed at once): after a quick failure
        with the pause and the full limit, after a time-out at once with
        ``SHORT_RETRY_SECONDS`` from the round's budget. Without budget left it is
        confirmed by one more failed round instead."""
        started = time.monotonic()
        status, detail = await attempt(None)
        retried = False
        key = (external_id, signal)
        needed = max(1, confirm_after or self.confirm_after)
        confirms = self._failures.get(key, 0) + 1 >= needed
        quick = time.monotonic() - started < QUICK_FAILURE
        unchecked = False  # a confirming failure without its second try
        if status is Status.DOWN and confirms and self.retry_seconds >= 0:
            if quick:
                if self.retry_seconds:
                    await asyncio.sleep(self.retry_seconds)
                started, retried = time.monotonic(), True
                status, detail = await attempt(None)
            elif self._afford(SHORT_RETRY_SECONDS):
                started, retried = time.monotonic(), True
                status, detail = await attempt(SHORT_RETRY_SECONDS)
            else:
                unchecked = True
        took = int((time.monotonic() - started) * 1000)
        history = self._history.setdefault(external_id, deque(maxlen=HISTORY))
        history.appendleft(CheckRecord(now(), signal, status, detail, took, retried))
        if status is not Status.DOWN:
            self._failures.pop(key, None)
            return status, (f"{detail} (on the second try)" if retried else detail), False
        failed = self._failures[key] = self._failures.get(key, 0) + 1
        if failed >= needed and not (unchecked and failed == needed):
            return Status.DOWN, detail, False
        if unchecked:
            return (
                Status.DEGRADED,
                f"not confirmed yet, {failed} of {needed} checks failed, no time for a "
                f"second try this round: {detail}",
                True,
            )
        return (
            Status.DEGRADED,
            f"not confirmed yet, {failed} of {needed} checks failed: {detail}",
            True,
        )

    def recent(self, external_id: str) -> list[CheckRecord]:
        return list(self._history.get(external_id, ()))

    def keep(self, external_ids: set[str]) -> None:
        """Forget what is no longer checked."""
        for gone in set(self._history) - external_ids:
            del self._history[gone]
        for key in [k for k in self._failures if k[0] not in external_ids]:
            del self._failures[key]


class CheckRounds:
    """Runs all checks of a sync within ``SYNC_BUDGET_SECONDS``.

    Checks the budget cuts off run first in the next round, so the same ones are not
    left out every time; until then their last observation is reported again with its
    own time, so it goes stale (last known status) instead of disappearing (unknown).
    """

    def __init__(self) -> None:
        self._last: dict[tuple[str, str], StatusObservation] = {}
        self._behind: set[tuple[str, str]] = set()

    async def run[C](
        self,
        checks: Sequence[C],
        key: Callable[[C], tuple[str, str]],
        run: Callable[[C], Coroutine[Any, Any, StatusObservation]],
    ) -> list[StatusObservation]:
        if not checks:
            return []
        # The semaphore admits waiting checks in order: the ones left behind go first.
        ordered = sorted(checks, key=lambda c: key(c) not in self._behind)
        tasks = {asyncio.create_task(run(c)): key(c) for c in ordered}
        done, pending = await asyncio.wait(tasks, timeout=SYNC_BUDGET_SECONDS)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        results = [t.result() for t in done if not t.cancelled() and t.exception() is None]
        finished = {(o.external_id, o.signal) for o in results}
        wanted = set(tasks.values())
        self._last = {k: v for k, v in self._last.items() if k in wanted}
        self._last.update(((o.external_id, o.signal), o) for o in results)
        self._behind = wanted - finished
        return results + [self._last[k] for k in self._behind if k in self._last]


@dataclass(frozen=True, slots=True)
class ProbeEndpoint:
    name: str
    url: str
    zone: str | None = None
    expect_status: tuple[int | str, ...] = ()
    """Accepted HTTP status codes or classes ("2xx"); empty means 200 to 399."""
    tags: tuple[str, ...] = ()
    confirm_after: int | None = None
    """Failed rounds in a row before down; None: the source's setting."""

    @property
    def host(self) -> str:
        return urlsplit(self.url).hostname or ""

    @property
    def port(self) -> int:
        parts = urlsplit(self.url)
        return parts.port or (443 if parts.scheme == "https" else 80)

    @property
    def https(self) -> bool:
        return urlsplit(self.url).scheme == "https"


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def site_id(e: ProbeEndpoint) -> str:
    return f"site:{e.name}"


def dns_id(host: str) -> str:
    return f"dns:{host}"


def cert_id(host: str, port: int) -> str:
    return f"cert:{host}:{port}"


@dataclass(frozen=True, slots=True)
class _Check:
    external_id: str
    signal: str
    endpoint: ProbeEndpoint


class ProbeConnector(Connector):
    kind: ClassVar[str] = "probe"
    capabilities: ClassVar[frozenset[Capability]] = frozenset(
        {Capability.SYNC_RESOURCES, Capability.GET_STATUS}
    )

    def __init__(
        self,
        endpoints: Sequence[ProbeEndpoint],
        clock: Clock,
        *,
        ttl_seconds: int = 180,
        http_client: httpx2.AsyncClient | None = None,
        ssl_context: ssl.SSLContext | None = None,
        confirm_after: int = CONFIRM_AFTER,
        retry_seconds: float | None = None,
        guard: EgressGuard | None = None,
    ) -> None:
        """``http_client`` and ``ssl_context`` are for tests (e.g. a private CA).
        ``guard``: where checks may connect (the console always passes one)."""
        self._endpoints = list(endpoints)
        self._clock = clock
        self._ttl = ttl_seconds
        self._guard = guard
        self._client = http_client or probe_client(guard)
        self._slots = asyncio.Semaphore(MAX_PARALLEL)
        self._rounds = CheckRounds()
        self._ssl_context = ssl_context
        self._confirm = Confirmations(confirm_after, retry_seconds)

    # --- Inventory ---

    def _checks(self) -> list[_Check]:
        checks: dict[str, _Check] = {}
        for e in self._endpoints:
            checks[site_id(e)] = _Check(site_id(e), "http", e)
            if e.host and not _is_ip(e.host):
                checks.setdefault(dns_id(e.host), _Check(dns_id(e.host), "resolution", e))
            if e.https:
                key = cert_id(e.host, e.port)
                checks.setdefault(key, _Check(key, "validity", e))
        return list(checks.values())

    async def sync_resources(self) -> InventorySnapshot:
        resources: dict[str, ResourceRecord] = {}
        relations: list[RelationRecord] = []
        for e in self._endpoints:
            resources[site_id(e)] = ResourceRecord(
                external_id=site_id(e),
                type=ResourceType.WEBSITE,
                name=e.name,
                zone=e.zone,
                # Without the query: it is shown in the console and stored.
                attributes={"url": e.url.split("?", 1)[0]},
                tags=e.tags,
            )
            if e.host and not _is_ip(e.host):
                resources.setdefault(
                    dns_id(e.host),
                    ResourceRecord(dns_id(e.host), ResourceType.DNS_RECORD, e.host, e.zone),
                )
                relations.append(
                    RelationRecord(site_id(e), dns_id(e.host), RelationType.DEPENDS_ON)
                )
            if e.https:
                key = cert_id(e.host, e.port)
                resources.setdefault(
                    key,
                    ResourceRecord(
                        key,
                        ResourceType.CERTIFICATE,
                        f"{e.host} certificate",
                        e.zone,
                        {"host": e.host, "port": e.port},
                    ),
                )
                relations.append(RelationRecord(site_id(e), key, RelationType.DEPENDS_ON))
        return InventorySnapshot(resources=list(resources.values()), relations=relations)

    # --- Status ---

    async def get_status(self) -> Sequence[StatusObservation]:
        """Results within ``SYNC_BUDGET_SECONDS`` (see ``CheckRounds``)."""
        self._confirm.start_round()
        return await self._rounds.run(
            self._checks(), lambda c: (c.external_id, c.signal), self._run
        )

    async def get_status_of(self, external_id: str) -> Sequence[StatusObservation]:
        return [await self._run(c) for c in self._checks() if c.external_id == external_id]

    async def _attempt(self, check: _Check, limit: float | None = None) -> tuple[Status, str]:
        seconds = limit or TIMEOUT_SECONDS
        async with self._slots:
            try:
                # One limit for the whole check: a server trickling bytes cannot
                # hold a slot longer than this.
                async with asyncio.timeout(seconds):
                    return await self._check(check)
            except TimeoutError:
                return Status.DOWN, f"no complete answer within {seconds:.0f} s"

    async def _run(self, check: _Check) -> StatusObservation:
        status, detail, unconfirmed = await self._confirm.check(
            check.external_id,
            check.signal,
            lambda limit: self._attempt(check, limit),
            self._clock.now,
            check.endpoint.confirm_after,
        )
        return StatusObservation(
            external_id=check.external_id,
            signal=check.signal,
            status=status,
            observed_at=self._clock.now(),
            ttl_seconds=self._ttl,
            detail=detail,
            unconfirmed=unconfirmed,
        )

    def recent_checks(self, external_id: str) -> Sequence[CheckRecord]:
        return self._confirm.recent(external_id)

    async def _check(self, check: _Check) -> tuple[Status, str]:
        if check.signal == "http":
            return await self._http(check.endpoint)
        if check.signal == "resolution":
            return await self._dns(check.endpoint.host)
        return await self._tls(check.endpoint.host, check.endpoint.port)

    async def _http(self, e: ProbeEndpoint) -> tuple[Status, str]:
        return await http_check(self._client, e.url, e.expect_status)

    async def _dns(self, host: str) -> tuple[Status, str]:
        loop = asyncio.get_running_loop()
        try:
            infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        except socket.gaierror:
            return Status.DOWN, "does not resolve"
        addresses = sorted({str(info[4][0]) for info in infos})
        return Status.HEALTHY, "resolves to " + ", ".join(addresses[:4])

    async def _tls(self, host: str, port: int) -> tuple[Status, str]:
        context = self._ssl_context or ssl.create_default_context()
        try:
            _, writer = await open_connection(self._guard, host, port, ssl_context=context)
        except EgressRefused as exc:
            return Status.MISCONFIGURED, str(exc)
        except ssl.SSLCertVerificationError as exc:
            return Status.DOWN, f"certificate not trusted: {exc.verify_message}"
        except (ssl.SSLError, OSError) as exc:
            return Status.DOWN, f"TLS connection failed ({type(exc).__name__})"
        try:
            cert = writer.get_extra_info("peercert") or {}
        finally:
            writer.close()
            await asyncio.gather(writer.wait_closed(), return_exceptions=True)
        return evaluate_certificate(cert, self._clock.now())

    async def close(self) -> None:
        await self._client.aclose()


def probe_client(guard: EgressGuard | None = None) -> httpx2.AsyncClient:
    """The client every probe uses: no redirects, bounded time, identifiable, and under
    ``guard``; no proxy from the environment (the address checked is the one used)."""
    return guarded_client(
        guard,
        timeout=TIMEOUT_SECONDS,
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT},
        trust_env=guard is None,
    )


def accepted(code: int, expect_status: Sequence[int | str] = ()) -> bool:
    """``code`` is one of ``expect_status`` (a code, or its class such as ``"2xx"``);
    without any, 200 to 399."""
    if not expect_status:
        return 200 <= code < 400
    return code in expect_status or f"{code // 100}xx" in expect_status


async def http_check(
    client: httpx2.AsyncClient, url: str, expect_status: Sequence[int | str] = ()
) -> tuple[Status, str]:
    """``GET`` and read the status line only; ``expect_status`` (codes, or classes such
    as ``"2xx"``) empty means 200 to 399."""
    started = time.monotonic()
    try:
        async with client.stream("GET", url) as response:
            code = response.status_code
    except httpx2.TimeoutException:
        return Status.DOWN, "no response in time"
    except httpx2.ConnectError as exc:
        if isinstance(exc.__cause__, EgressRefused):
            return Status.MISCONFIGURED, str(exc.__cause__)
        return Status.DOWN, _connect_reason(exc)
    except httpx2.HTTPError as exc:
        return Status.DOWN, f"request failed ({type(exc).__name__})"
    elapsed = time.monotonic() - started
    expected = accepted(code, expect_status)
    text = f"HTTP {code} in {elapsed * 1000:.0f} ms"
    if not expected:
        return (Status.DOWN if code >= 500 else Status.DEGRADED), f"{text} (unexpected)"
    if elapsed > SLOW_SECONDS:
        return Status.DEGRADED, f"{text} (slow)"
    return Status.HEALTHY, text


async def tcp_check(host: str, port: int, guard: EgressGuard | None = None) -> tuple[Status, str]:
    """Open a TCP connection and close it at once; nothing is sent."""
    started = time.monotonic()
    try:
        _, writer = await open_connection(guard, host, port)
    except EgressRefused as exc:
        return Status.MISCONFIGURED, str(exc)
    except socket.gaierror:
        return Status.DOWN, "does not resolve"
    except ConnectionRefusedError:
        return Status.DOWN, f"port {port} refused the connection"
    except OSError as exc:
        return Status.DOWN, f"connection failed ({type(exc).__name__})"
    elapsed = time.monotonic() - started
    writer.close()
    await asyncio.gather(writer.wait_closed(), return_exceptions=True)
    text = f"port {port} open in {elapsed * 1000:.0f} ms"
    return (Status.DEGRADED, f"{text} (slow)") if elapsed > SLOW_SECONDS else (Status.HEALTHY, text)


def _connect_reason(exc: BaseException) -> str:
    reason = tls_failure(exc)
    return f"TLS error: {reason}" if reason else "connection failed"


def evaluate_certificate(cert: Mapping[str, object], now: datetime) -> tuple[Status, str]:
    """Validity of a verified peer certificate (``ssl.SSLSocket.getpeercert()`` format)."""
    not_after = cert.get("notAfter")
    if not isinstance(not_after, str):
        return Status.UNKNOWN, "no expiry date in certificate"
    expires = datetime.fromtimestamp(ssl.cert_time_to_seconds(not_after), UTC)
    days = (expires - now).total_seconds() / 86400
    issuer = _issuer(cert)
    if days < 0:
        return Status.DOWN, f"expired {-days:.0f} day(s) ago{issuer}"
    if days < CERT_WARNING_DAYS:
        return Status.DEGRADED, f"expires in {days:.0f} day(s){issuer}"
    return Status.HEALTHY, f"valid for {days:.0f} more days{issuer}"


def _issuer(cert: Mapping[str, object]) -> str:
    issuer = cert.get("issuer")
    if not isinstance(issuer, tuple):
        return ""
    for rdn in issuer:
        for key, value in rdn:
            if key in ("organizationName", "commonName"):
                return f", issued by {value}"
    return ""
