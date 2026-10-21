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
from collections.abc import Callable, Coroutine, Mapping, Sequence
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
from nexus3d.domain import Capability, RelationType, ResourceType, Status
from nexus3d.domain.clock import Clock

USER_AGENT = "Nexus3d-probe (read-only)"
TIMEOUT_SECONDS = 8.0
"""Per check, for the whole check (connect, TLS, headers)."""
SYNC_BUDGET_SECONDS = 45.0
"""All checks of one sync; below the 60 s sync limit, so partial results are kept."""
SLOW_SECONDS = 3.0
CERT_WARNING_DAYS = 14
MAX_PARALLEL = 32
"""With 500 endpoints (up to 3 checks each) a sync still ends in about a minute."""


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
    expect_status: tuple[int, ...] = ()
    """Accepted HTTP status codes; empty means 200 to 399."""
    tags: tuple[str, ...] = ()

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
    ) -> None:
        """``http_client`` and ``ssl_context`` are for tests (e.g. a private CA)."""
        self._endpoints = list(endpoints)
        self._clock = clock
        self._ttl = ttl_seconds
        self._client = http_client or probe_client()
        self._slots = asyncio.Semaphore(MAX_PARALLEL)
        self._rounds = CheckRounds()
        self._ssl_context = ssl_context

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
        return await self._rounds.run(
            self._checks(), lambda c: (c.external_id, c.signal), self._run
        )

    async def get_status_of(self, external_id: str) -> Sequence[StatusObservation]:
        return [await self._run(c) for c in self._checks() if c.external_id == external_id]

    async def _run(self, check: _Check) -> StatusObservation:
        async with self._slots:
            try:
                # One limit for the whole check: a server trickling bytes cannot
                # hold a slot longer than this.
                async with asyncio.timeout(TIMEOUT_SECONDS):
                    status, detail = await self._check(check)
            except TimeoutError:
                status, detail = Status.DOWN, f"no complete answer within {TIMEOUT_SECONDS:.0f} s"
        return StatusObservation(
            external_id=check.external_id,
            signal=check.signal,
            status=status,
            observed_at=self._clock.now(),
            ttl_seconds=self._ttl,
            detail=detail,
        )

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
            _, writer = await asyncio.open_connection(host, port, ssl=context, server_hostname=host)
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


def probe_client() -> httpx2.AsyncClient:
    """The client every probe uses: no redirects, bounded time, identifiable."""
    return httpx2.AsyncClient(
        timeout=TIMEOUT_SECONDS, follow_redirects=False, headers={"User-Agent": USER_AGENT}
    )


async def http_check(
    client: httpx2.AsyncClient, url: str, expect_status: Sequence[int] = ()
) -> tuple[Status, str]:
    """``GET`` and read the status line only; ``expect_status`` empty means 200 to 399."""
    started = time.monotonic()
    try:
        async with client.stream("GET", url) as response:
            code = response.status_code
    except httpx2.TimeoutException:
        return Status.DOWN, "no response in time"
    except httpx2.ConnectError as exc:
        return Status.DOWN, _connect_reason(exc)
    except httpx2.HTTPError as exc:
        return Status.DOWN, f"request failed ({type(exc).__name__})"
    elapsed = time.monotonic() - started
    expected = code in expect_status if expect_status else 200 <= code < 400
    text = f"HTTP {code} in {elapsed * 1000:.0f} ms"
    if not expected:
        return (Status.DOWN if code >= 500 else Status.DEGRADED), f"{text} (unexpected)"
    if elapsed > SLOW_SECONDS:
        return Status.DEGRADED, f"{text} (slow)"
    return Status.HEALTHY, text


async def tcp_check(host: str, port: int) -> tuple[Status, str]:
    """Open a TCP connection and close it at once; nothing is sent."""
    started = time.monotonic()
    try:
        _, writer = await asyncio.open_connection(host, port)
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
    seen: BaseException | None = exc
    for _ in range(10):  # the TLS error sits somewhere in the exception chain
        if seen is None:
            break
        if isinstance(seen, ssl.SSLCertVerificationError):
            return f"TLS error: {seen.verify_message}"
        if isinstance(seen, ssl.SSLError) or "CERTIFICATE_VERIFY_FAILED" in str(seen):
            return "TLS error: certificate not trusted"
        seen = seen.__cause__ or seen.__context__
    return "connection failed"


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
