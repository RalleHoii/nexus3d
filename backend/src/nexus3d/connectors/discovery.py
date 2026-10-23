"""Devices around agent hosts (ADR 0027).

An agent reports the neighbours its host's kernel knows. The report is untrusted data
(anyone on the LAN can answer ARP or set a reverse-DNS name): it is checked field by
field and bounded here. ``Neighbourhood`` keeps what was seen for a day, shared by all
agent sources, so a device does not flicker when the kernel forgets it and appears
once even when several agents see it.
"""

import ipaddress
import json
import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

MAX_INTERFACES = 32
MAX_SUBNETS = 8
MAX_DEVICES = 1024
MAX_ADDRESSES = 8
MAX_KEPT = 2048
"""Devices kept per server over the retention time (a LAN that keeps inventing new
hardware addresses cannot grow this without bound)."""
RETAIN = timedelta(hours=24)

_MAC = re.compile(r"^[0-9a-f]{2}(?::[0-9a-f]{2}){5}$")
_INTERFACE = re.compile(r"^[A-Za-z0-9_.@-]{1,15}$")
_HOSTNAME = re.compile(
    r"^(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$"
)

Network = ipaddress.IPv4Network | ipaddress.IPv6Network


@dataclass(frozen=True, slots=True)
class Sighting:
    """One device in a report."""

    mac: str
    addresses: tuple[str, ...]
    subnets: tuple[str, ...]
    reachable: bool
    name: str | None


@dataclass(frozen=True, slots=True)
class Report:
    macs: frozenset[str]
    """The host's own interfaces: never devices."""
    subnets: tuple[tuple[str, str], ...]
    """(subnet, interface) of the host's real networks."""
    devices: tuple[Sighting, ...]


def _mac(value: Any) -> str | None:
    return value if isinstance(value, str) and _MAC.match(value) else None


def _network(value: Any) -> Network | None:
    if not isinstance(value, str) or len(value) > 50:
        return None
    try:
        return ipaddress.ip_network(value, strict=True)
    except ValueError:
        return None


def _items(value: Any, limit: int) -> list[Any]:
    return value[:limit] if isinstance(value, list) else []


def parse_report(body: bytes) -> Report:
    """The checked report; entries that do not fit are left out. Raises ``ValueError``
    when the body is not a report at all."""
    data = json.loads(body)
    if not isinstance(data, dict):
        raise ValueError("not a report")
    macs: set[str] = set()
    subnets: dict[str, str] = {}
    for item in _items(data.get("interfaces"), MAX_INTERFACES):
        if not isinstance(item, dict):
            continue
        name, mac = item.get("name"), _mac(item.get("mac"))
        if mac:
            macs.add(mac)
        if not isinstance(name, str) or not _INTERFACE.match(name):
            continue
        for raw in _items(item.get("subnets"), MAX_SUBNETS):
            if (net := _network(raw)) is not None and not net.is_loopback:
                subnets.setdefault(str(net), name)
    networks = [ipaddress.ip_network(s) for s in subnets]
    devices: dict[str, Sighting] = {}
    for item in _items(data.get("devices"), MAX_DEVICES):
        mac = _mac(item.get("mac")) if isinstance(item, dict) else None
        if mac is None or mac in macs or mac in devices or not isinstance(item, dict):
            continue
        addresses: list[str] = []
        inside: set[str] = set()
        for raw in _items(item.get("addresses"), MAX_ADDRESSES):
            try:
                address = ipaddress.ip_address(raw) if isinstance(raw, str) else None
            except ValueError:
                address = None
            if address is None:
                continue
            net = next((n for n in networks if address in n), None)
            if net is not None and str(address) not in addresses:
                addresses.append(str(address))
                inside.add(str(net))
        if not addresses:
            continue
        name = item.get("name")
        devices[mac] = Sighting(
            mac=mac,
            addresses=tuple(addresses),
            subnets=tuple(sorted(inside)),
            reachable=item.get("reachable") is True,
            name=name if isinstance(name, str) and _HOSTNAME.match(name) else None,
        )
    return Report(
        macs=frozenset(macs),
        subnets=tuple(sorted(subnets.items())),
        devices=tuple(devices.values()),
    )


def _outside(sighting: Sighting, docker: Collection[Network]) -> Sighting | None:
    """The device without its addresses inside the host's Docker networks."""
    kept = tuple(
        a for a in sighting.addresses if not any(ipaddress.ip_address(a) in n for n in docker)
    )
    if not kept:
        return None
    subnets = tuple(
        s
        for s in sighting.subnets
        if any(ipaddress.ip_address(a) in ipaddress.ip_network(s) for a in kept)
    )
    return Sighting(sighting.mac, kept, subnets, sighting.reachable, sighting.name)


@dataclass(frozen=True, slots=True)
class Known:
    """A device as it was last seen by one server."""

    sighting: Sighting
    last_seen: datetime


@dataclass(frozen=True, slots=True)
class Summary:
    reported_at: datetime
    sees_lan: bool
    """False: the agent saw only Docker's networks (no host networking)."""
    devices: int


class Neighbourhood:
    """What the agents saw, kept in memory for ``RETAIN`` (ADR 0027)."""

    def __init__(self) -> None:
        self._seen: dict[str, dict[str, Known]] = {}
        self._own: dict[str, frozenset[str]] = {}
        self._excluded: dict[str, frozenset[str]] = {}
        self._lans: dict[str, tuple[tuple[str, str], ...]] = {}
        self._reported: dict[str, datetime] = {}

    def record(
        self,
        source: str,
        report: Report,
        docker: Iterable[str],
        excluded: Collection[str],
        now: datetime,
    ) -> None:
        """Take a server's report; ``docker`` are the subnets of its Docker networks."""
        nets = [n for n in (_network(d) for d in docker) if n is not None]
        lans = tuple(
            (s, i)
            for s, i in report.subnets
            if not any(ipaddress.ip_network(s).overlaps(n) for n in nets)
        )
        lan_names = {s for s, _ in lans}
        seen = self._seen.setdefault(source, {})
        for sighting in report.devices:
            kept = _outside(sighting, nets)
            if kept is None or not lan_names.intersection(kept.subnets):
                continue
            subnets = tuple(s for s in kept.subnets if s in lan_names)
            seen[kept.mac] = Known(
                Sighting(kept.mac, kept.addresses, subnets, kept.reachable, kept.name), now
            )
        for mac in [m for m, k in seen.items() if now - k.last_seen > RETAIN]:
            del seen[mac]
        if len(seen) > MAX_KEPT:
            for mac, _ in sorted(seen.items(), key=lambda item: item[1].last_seen)[
                : len(seen) - MAX_KEPT
            ]:
                del seen[mac]
        self._own[source] = report.macs
        self._excluded[source] = frozenset(excluded)
        self._lans[source] = lans
        self._reported[source] = now

    def lans(self, source: str) -> tuple[tuple[str, str], ...]:
        """(subnet, interface) of the server's own networks, from its last report."""
        return self._lans.get(source, ())

    def devices(self, source: str, now: datetime) -> list[Known]:
        """The devices to show under this server: seen within ``RETAIN``, not excluded,
        not an agent host, and not shown under a server whose name comes first."""
        own = frozenset().union(*self._own.values())
        excluded = self._excluded.get(source, frozenset())
        out = []
        for mac, known in sorted(self._seen.get(source, {}).items()):
            if now - known.last_seen > RETAIN or mac in excluded or mac in own:
                continue
            if any(
                other < source
                and mac not in self._excluded.get(other, frozenset())
                and (k := seen.get(mac)) is not None
                and now - k.last_seen <= RETAIN
                for other, seen in self._seen.items()
            ):
                continue
            out.append(known)
        return out

    def summary(self, source: str, now: datetime) -> Summary | None:
        """The last report of a server, or None before the first."""
        at = self._reported.get(source)
        if at is None:
            return None
        return Summary(at, bool(self._lans.get(source)), len(self.devices(source, now)))

    def seen_by(self, mac: str, now: datetime) -> list[str]:
        """The servers that saw this device within ``RETAIN``."""
        return sorted(
            source
            for source, seen in self._seen.items()
            if (k := seen.get(mac)) is not None and now - k.last_seen <= RETAIN
        )

    def keep(self, sources: Collection[str]) -> None:
        """Forget servers that are no longer configured."""
        for table in (self._seen, self._own, self._excluded, self._lans, self._reported):
            for source in [s for s in table if s not in sources]:
                del table[source]
