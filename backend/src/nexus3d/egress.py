"""The egress rules in force: the administrators' choice (Settings → Security), fixed by
the operator where set, and what Nexus3d knows about itself (its port, its addresses,
the networks of its compose file's internal services). See ``nexus3d.domain.egress``."""

import contextlib
import ipaddress
import logging
import socket
from pathlib import Path

from nexus3d.domain.egress import (
    INTERNAL_SERVICES,
    Address,
    EgressPolicy,
    Network,
    parse_networks,
)
from nexus3d.preferences.store import EgressPreference
from nexus3d.settings import Settings

log = logging.getLogger(__name__)
ROUTES = Path("/proc/net/route")


def attached_networks(routes: str) -> list[ipaddress.IPv4Network]:
    """The IPv4 networks this machine is attached to (``/proc/net/route``), without the
    default route."""
    out: list[ipaddress.IPv4Network] = []
    for line in routes.splitlines()[1:]:
        fields = line.split()
        if len(fields) < 8 or fields[1] == "00000000":
            continue
        try:
            destination = ipaddress.IPv4Address(int(fields[1], 16).to_bytes(4, "little"))
            mask = ipaddress.IPv4Address(int(fields[7], 16).to_bytes(4, "little"))
            out.append(ipaddress.IPv4Network(f"{destination}/{mask}", strict=False))
        except ValueError:
            continue
    return out


def internal_networks(routes: str | None = None) -> tuple[Network, ...]:
    """The networks the compose file's internal services (the socket proxy) are on, as
    far as this machine is attached to them: never checked. Empty outside compose."""
    found: list[Network] = []
    try:
        text = ROUTES.read_text() if routes is None else routes
    except OSError:
        return ()
    attached = attached_networks(text)
    for name in sorted(INTERNAL_SERVICES):
        try:
            addresses = {info[4][0] for info in socket.getaddrinfo(name, None)}
        except OSError:
            continue
        for text_address in addresses:
            address = ipaddress.ip_address(str(text_address).split("%", 1)[0])
            found.extend(n for n in attached if address in n and n not in found)
    if found:
        log.info("internal service networks never checked: %s", ", ".join(map(str, found)))
    return tuple(found)


def own_addresses(settings: Settings) -> frozenset[Address]:
    """The addresses Nexus3d can be reached at on this machine (with its port)."""
    out: set[Address] = set()
    with contextlib.suppress(ValueError):
        out.add(ipaddress.ip_address(settings.host))
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None):
            out.add(ipaddress.ip_address(str(info[4][0]).split("%", 1)[0]))
    except OSError:
        pass
    return frozenset(a for a in out if not a.is_unspecified)


def policy_of(
    preference: EgressPreference,
    settings: Settings,
    internal: tuple[Network, ...] = (),
    own: frozenset[Address] = frozenset(),
) -> EgressPolicy:
    return EgressPolicy(
        lan=preference.lan if settings.egress_lan is None else settings.egress_lan,
        loopback=(
            preference.loopback if settings.egress_loopback is None else settings.egress_loopback
        ),
        networks=parse_networks(preference.networks),
        own_port=settings.port,
        own_addresses=own,
        internal=internal,
    )
