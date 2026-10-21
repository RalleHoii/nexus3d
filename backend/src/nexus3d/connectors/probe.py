"""Probe connector: checks endpoints the operator declared (HTTP, DNS, TLS).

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
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import ClassVar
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
TIMEOUT_SECONDS = 10.0
SLOW_SECONDS = 3.0
CERT_WARNING_DAYS = 14
MAX_PARALLEL = 10


@dataclass(frozen=True, slots=True)
class ProbeEndpoint:
    name: str
    url: str
    zone: str | None = None
    expect_status: tuple[int, ...] = ()
    """Accepted HTTP status codes; empty means 200 to 399."""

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
        self._client = http_client or httpx2.AsyncClient(
            timeout=TIMEOUT_SECONDS,
            follow_redirects=False,
            headers={"User-Agent": USER_AGENT},
        )
        self._slots = asyncio.Semaphore(MAX_PARALLEL)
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
                attributes={"url": e.url},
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
        return await asyncio.gather(*(self._run(c) for c in self._checks()))

    async def get_status_of(self, external_id: str) -> Sequence[StatusObservation]:
        return [await self._run(c) for c in self._checks() if c.external_id == external_id]

    async def _run(self, check: _Check) -> StatusObservation:
        async with self._slots:
            if check.signal == "http":
                status, detail = await self._http(check.endpoint)
            elif check.signal == "resolution":
                status, detail = await self._dns(check.endpoint.host)
            else:
                status, detail = await self._tls(check.endpoint.host, check.endpoint.port)
        return StatusObservation(
            external_id=check.external_id,
            signal=check.signal,
            status=status,
            observed_at=self._clock.now(),
            ttl_seconds=self._ttl,
            detail=detail,
        )

    async def _http(self, e: ProbeEndpoint) -> tuple[Status, str]:
        started = time.monotonic()
        try:
            async with self._client.stream("GET", e.url) as response:
                code = response.status_code
        except httpx2.TimeoutException:
            return Status.DOWN, f"no response within {TIMEOUT_SECONDS:.0f} s"
        except httpx2.ConnectError as exc:
            return Status.DOWN, _connect_reason(exc)
        except httpx2.HTTPError as exc:
            return Status.DOWN, f"request failed ({type(exc).__name__})"
        elapsed = time.monotonic() - started
        expected = code in e.expect_status if e.expect_status else 200 <= code < 400
        text = f"HTTP {code} in {elapsed * 1000:.0f} ms"
        if not expected:
            return (Status.DOWN if code >= 500 else Status.DEGRADED), f"{text} (unexpected)"
        if elapsed > SLOW_SECONDS:
            return Status.DEGRADED, f"{text} (slow)"
        return Status.HEALTHY, text

    async def _dns(self, host: str) -> tuple[Status, str]:
        loop = asyncio.get_running_loop()
        try:
            async with asyncio.timeout(TIMEOUT_SECONDS):
                infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        except TimeoutError:
            return Status.DOWN, "resolution timed out"
        except socket.gaierror:
            return Status.DOWN, "does not resolve"
        addresses = sorted({str(info[4][0]) for info in infos})
        return Status.HEALTHY, "resolves to " + ", ".join(addresses[:4])

    async def _tls(self, host: str, port: int) -> tuple[Status, str]:
        context = self._ssl_context or ssl.create_default_context()
        try:
            async with asyncio.timeout(TIMEOUT_SECONDS):
                _, writer = await asyncio.open_connection(
                    host, port, ssl=context, server_hostname=host
                )
        except TimeoutError:
            return Status.DOWN, "TLS handshake timed out"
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
