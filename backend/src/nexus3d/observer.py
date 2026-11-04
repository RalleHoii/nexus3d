"""When Nexus3d itself is cut off (ADR 0029 addendum): most outside checks and a local
source fail in the same round, and a self-test finds the observer's own network at
fault. Then that is one cause, not an outage of everything it watches: what failed is
shown as unknown, and one incident opens for Nexus3d itself."""

import asyncio
import ipaddress
import socket
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus3d.domain import Status, SyncErrorCode
from nexus3d.inventory.models import ResourceRow, SourceRow, StatusSampleRow

OBSERVER_DETAIL = "not checked: Nexus3d cannot reach its targets"
EXTERNAL_KINDS = frozenset({"probe"})
"""Sources whose checks go out to sites, names and certificates."""
IGNORED_KINDS = frozenset({"mock"})
"""The demo: it never leaves the process."""
CUT_OFF = frozenset({SyncErrorCode.UNREACHABLE.value, SyncErrorCode.TIMEOUT.value})
MIN_EXTERNAL = 2
SELF_TEST_SECONDS = 2.0
MAX_NAMES = 3
ROUTES = Path("/proc/net/route")


@dataclass(frozen=True, slots=True)
class RoundOutcome:
    """How the checks of one round went."""

    external: int
    external_failed: int
    local: int
    local_failed: int
    hostnames: tuple[str, ...]
    """Names the outside checks resolve (for the DNS part of the self-test)."""

    @property
    def suspicious(self) -> bool:
        """Most outside checks and at least one local source failed; or, with no
        outside checks, every one of at least two local sources."""
        if self.external >= MIN_EXTERNAL:
            return self.external_failed * 2 > self.external and self.local_failed >= 1
        return self.external == 0 and self.local >= 2 and self.local_failed == self.local


def _failed(sample: StatusSampleRow) -> bool:
    return sample.status is Status.DOWN or sample.unconfirmed


def _round_samples(
    session: Session, since: datetime
) -> list[tuple[SourceRow, ResourceRow, StatusSampleRow]]:
    rows = session.execute(
        select(SourceRow, ResourceRow, StatusSampleRow)
        .join(ResourceRow, ResourceRow.source_id == SourceRow.id)
        .join(StatusSampleRow, StatusSampleRow.resource_id == ResourceRow.id)
        .where(
            ResourceRow.removed_at.is_(None),
            StatusSampleRow.collected_at >= since,
            StatusSampleRow.simulated.is_(False),
            SourceRow.kind.not_in(IGNORED_KINDS),
        )
    )
    return [(source, resource, sample) for source, resource, sample in rows]


def _cut_off(session: Session, since: datetime) -> list[SourceRow]:
    """Sources that could not be reached in this round."""
    return [
        s
        for s in session.scalars(
            select(SourceRow).where(
                SourceRow.last_sync_error.is_not(None), SourceRow.kind.not_in(IGNORED_KINDS)
            )
        )
        if (s.last_sync_at is None or s.last_sync_at < since)
        and (s.last_sync_error or "").split(":", 1)[0] in CUT_OFF
    ]


def assess_round(session: Session, since: datetime) -> RoundOutcome:
    """The round that started at ``since``, from what it stored."""
    external = external_failed = 0
    local_failed_names: set[str] = set()
    local_names = {
        s.name
        for s in session.scalars(
            select(SourceRow).where(
                SourceRow.kind.not_in(EXTERNAL_KINDS | IGNORED_KINDS),
                SourceRow.last_sync_at.is_not(None) | SourceRow.last_sync_error.is_not(None),
            )
        )
    }
    names = sorted(
        external_id.removeprefix("dns:")
        for external_id in session.scalars(
            select(ResourceRow.external_id)
            .join(SourceRow, SourceRow.id == ResourceRow.source_id)
            .where(
                SourceRow.kind.in_(EXTERNAL_KINDS),
                ResourceRow.removed_at.is_(None),
                ResourceRow.external_id.startswith("dns:"),
            )
        )
    )
    manual: dict[str, list[bool]] = {}
    for source, _resource, sample in _round_samples(session, since):
        if source.kind in EXTERNAL_KINDS:
            external += 1
            external_failed += _failed(sample)
        else:
            manual.setdefault(source.name, []).append(_failed(sample))
    for name, results in manual.items():
        if results and sum(results) * 2 > len(results):
            local_failed_names.add(name)
    local_failed_names |= {s.name for s in _cut_off(session, since)}
    return RoundOutcome(
        external=external,
        external_failed=external_failed,
        local=len(local_names),
        local_failed=len(local_failed_names & local_names),
        hostnames=tuple(names[:MAX_NAMES]),
    )


def mask_round(session: Session, since: datetime) -> set[uuid.UUID]:
    """New failures of this round become "unknown": the observer could not check
    them. Returns what the outage touches: those resources and those of sources it could not
    reach."""
    affected: set[uuid.UUID] = set()
    for _source, resource, sample in _round_samples(session, since):
        # What failed before the outage stays as it was: its incident must not end
        # (and be told as resolved) only because the observer is cut off now.
        if _failed(sample) and resource.last_status not in (Status.DOWN, Status.DEGRADED):
            sample.status = Status.UNKNOWN
            sample.detail = OBSERVER_DETAIL
            sample.unconfirmed = False
            affected.add(resource.id)
    cut_off = [s.id for s in _cut_off(session, since)]
    if cut_off:
        affected |= set(
            session.scalars(
                select(ResourceRow.id).where(
                    ResourceRow.source_id.in_(cut_off), ResourceRow.removed_at.is_(None)
                )
            )
        )
    return affected


# --- The self-test ---


@dataclass(frozen=True, slots=True)
class SelfTest:
    """Each part: True passed, False failed, None could not tell."""

    gateway: bool | None
    dns: bool | None
    target: bool | None = None

    @property
    def failed(self) -> bool:
        return False in (self.gateway, self.dns, self.target)

    def reasons(self) -> list[str]:
        out = []
        if self.gateway is False:
            out.append("no route to the gateway")
        if self.dns is False:
            out.append("names do not resolve")
        if self.target is False:
            out.append("the self-test target is unreachable")
        return out


def default_gateway(routes: str) -> str | None:
    """The IPv4 default gateway from ``/proc/net/route``; "" when there is no default
    route at all."""
    for line in routes.splitlines()[1:]:
        fields = line.split()
        if len(fields) < 4 or fields[1] != "00000000":
            continue
        try:
            flags = int(fields[3], 16)
            raw = int(fields[2], 16)
        except ValueError:
            continue
        if flags & 0x1 and flags & 0x2:  # up, via a gateway
            return str(ipaddress.IPv4Address(raw.to_bytes(4, "little")))
    return ""


async def _reach(host: str, port: int, seconds: float) -> bool | None:
    """True: something answered (also a refusal); False: no route; None: no answer in
    time (a firewall may drop it)."""
    try:
        async with asyncio.timeout(seconds):
            _reader, writer = await asyncio.open_connection(host, port)
    except ConnectionRefusedError:
        return True
    except TimeoutError:
        return None
    except OSError:
        return False
    writer.close()
    return True


async def _gateway(seconds: float) -> bool | None:
    try:
        routes = await asyncio.to_thread(ROUTES.read_text)
    except OSError:
        return None  # not Linux, or no /proc: cannot tell
    gateway = default_gateway(routes)
    if gateway is None or gateway == "":
        return False if gateway == "" else None
    return await _reach(gateway, 53, seconds)


_RESOLVER = ThreadPoolExecutor(max_workers=MAX_NAMES, thread_name_prefix="self-test-dns")
"""Its own threads: a resolver that hangs must not take the threads the database work
runs in (``asyncio.to_thread``); a timed-out lookup keeps its thread until it ends."""


async def _resolves(name: str, seconds: float) -> bool:
    loop = asyncio.get_running_loop()
    try:
        async with asyncio.timeout(seconds):
            await loop.run_in_executor(
                _RESOLVER, partial(socket.getaddrinfo, name, None, type=socket.SOCK_STREAM)
            )
    except socket.gaierror as exc:
        # "No such name" is an answer: the resolver works.
        return exc.errno in (socket.EAI_NONAME, getattr(socket, "EAI_NODATA", -5))
    except (TimeoutError, OSError):
        return False
    return True


async def self_test(
    hostnames: tuple[str, ...], target: tuple[str, int] | None, seconds: float = SELF_TEST_SECONDS
) -> SelfTest:
    """Is the observer itself cut off? Bounded to ``seconds`` per part, run together."""

    async def dns() -> bool | None:
        if not hostnames:
            return None
        results = await asyncio.gather(*(_resolves(n, seconds) for n in hostnames))
        return any(results)

    async def reach() -> bool | None:
        if target is None:
            return None
        return await _reach(*target, seconds) is True

    gateway, resolved, reached = await asyncio.gather(_gateway(seconds), dns(), reach())
    return SelfTest(gateway=gateway, dns=resolved, target=reached)
