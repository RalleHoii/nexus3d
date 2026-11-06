"""Where Nexus3d may connect on behalf of what someone typed in (finding 1 of the test
against a real installation, 2026-11-05: checks to 127.0.0.1:8000, the socket proxy,
169.254.169.254 or any LAN address made Nexus3d a port scanner from its own position).

Applies to the checks of websites and of resources declared by hand, to alert channels
with a host of their own, and to the AI's base address. Not to the sources an
administrator configures for infrastructure (Docker, Proxmox): those are the
infrastructure.

- Always refused: "this" network (0.0.0.0/8, ::/128), link-local (169.254.0.0/16,
  fe80::/10) with the cloud metadata addresses, multicast, reserved and broadcast,
  Nexus3d's own address and port, the internal services of its compose file
  (``socket-proxy``) and the networks they are on.
- Loopback only when an administrator allows it (off by default); private networks
  (RFC 1918, ULA, shared address space) when allowed (on by default), optionally only
  the networks listed. Everything else (the internet) is allowed.
- A name is resolved once, the address checked, and the connection goes to exactly that
  address (no second lookup a DNS rebinding could answer differently).
"""

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field

type Address = ipaddress.IPv4Address | ipaddress.IPv6Address
type Network = ipaddress.IPv4Network | ipaddress.IPv6Network

ALWAYS_REFUSED: tuple[tuple[str, str], ...] = (
    ("0.0.0.0/8", "the 'this network' range"),
    ("::/128", "the unspecified address"),
    ("169.254.0.0/16", "a link-local address (cloud metadata lives there)"),
    ("fe80::/10", "a link-local address"),
    ("100.100.100.200/32", "a cloud metadata address"),
    ("168.63.129.16/32", "a cloud metadata address"),
    ("fd00:ec2::254/128", "a cloud metadata address"),
    ("224.0.0.0/4", "a multicast address"),
    ("ff00::/8", "a multicast address"),
    ("240.0.0.0/4", "a reserved or broadcast address"),
    ("192.0.0.0/24", "a reserved address"),
    ("64:ff9b:1::/48", "a reserved address"),
)
LOOPBACK = (ipaddress.ip_network("127.0.0.0/8"), ipaddress.ip_network("::1/128"))
PRIVATE = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("100.64.0.0/10"),  # shared address space (CGNAT, Tailscale)
    ipaddress.ip_network("fc00::/7"),
)
INTERNAL_SERVICES = frozenset({"socket-proxy"})
"""Host names of the services in Nexus3d's compose file whose networks hold nothing
else (the socket proxy's is internal): never checked, by name and by network."""
INTERNAL_NAMES = INTERNAL_SERVICES | {"tailscale"}
"""Never checked by name; the Tailscale sidecar (ADR 0036) shares the default network
with Nexus3d, which stays open to checks."""

_REFUSED = tuple((ipaddress.ip_network(n), why) for n, why in ALWAYS_REFUSED)
SETTINGS_HINT = "Settings → Security"


class EgressRefused(Exception):
    """A connection the rules do not allow; the message says why, fit to show."""


@dataclass(frozen=True, slots=True)
class EgressPolicy:
    lan: bool = True
    """Private networks (RFC 1918, ULA, shared address space) may be checked."""
    loopback: bool = False
    """The machine Nexus3d runs on may be checked (never Nexus3d's own port)."""
    networks: tuple[Network, ...] = ()
    """With ``lan``: if any, only these private networks."""
    own_port: int | None = None
    own_addresses: frozenset[Address] = frozenset()
    """Nexus3d's own port, on these addresses and on loopback."""
    internal: tuple[Network, ...] = field(default=())
    """The networks of the compose file's internal services (resolved at start)."""

    def refusal(self, address: Address, port: int | None = None) -> str | None:
        """Why a connection to ``address`` (and ``port``) is not allowed, or None."""
        address = _embedded(address)
        for network, why in _REFUSED:
            if address.version == network.version and address in network:
                return why
        if any(address.version == n.version and address in n for n in self.internal):
            return "a network of Nexus3d's internal services"
        own = any(address in n for n in LOOPBACK if n.version == address.version) or (
            address in self.own_addresses
        )
        if own and self.own_port is not None and port == self.own_port:
            return "Nexus3d itself"
        if any(address.version == n.version and address in n for n in LOOPBACK):
            return None if self.loopback else f"this machine (allowed under {SETTINGS_HINT})"
        # Private: RFC 1918, ULA, shared space, and what Python counts as private
        # (documentation and benchmarking ranges).
        if any(address.version == n.version and address in n for n in PRIVATE) or (
            address.is_private
        ):
            if not self.lan:
                return f"a private network (allowed under {SETTINGS_HINT})"
            if self.networks and not any(
                address.version == n.version and address in n for n in self.networks
            ):
                return f"a private network that is not listed under {SETTINGS_HINT}"
            return None
        return None

    def refusal_of_name(self, host: str) -> str | None:
        name = host.strip().rstrip(".").lower()
        if name in INTERNAL_NAMES or name == "localhost" or name.endswith(".localhost"):
            if name in INTERNAL_NAMES:
                return "an internal service of Nexus3d"
            return None if self.loopback else f"this machine (allowed under {SETTINGS_HINT})"
        return None


_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def _embedded(address: Address) -> Address:
    """The IPv4 address inside an IPv4-mapped (``::ffff:127.0.0.1``) or NAT64
    (``64:ff9b::7f00:1``) address, which reach that IPv4 address."""
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return address.ipv4_mapped
        if address in _NAT64:
            return ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
    return address


def literal(host: str) -> Address | None:
    try:
        return ipaddress.ip_address(host.strip().strip("[]"))
    except ValueError:
        return None


type Resolver = Callable[[str, int], Awaitable[Sequence[str]]]


async def system_resolver(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


@dataclass(slots=True)
class EgressGuard:
    """The policy in force (changed in place when an administrator changes it) and how
    names are resolved."""

    policy: EgressPolicy = field(default_factory=EgressPolicy)
    resolver: Resolver = system_resolver

    def check_static(self, host: str, port: int | None = None) -> str | None:
        """What can be told without a lookup (a literal address, a refused name): for
        refusing a check when it is saved."""
        found = literal(host)
        if found is not None:
            return self.policy.refusal(found, port)
        return self.policy.refusal_of_name(host)

    async def resolve(self, host: str, port: int) -> str:
        """The one address to connect to for ``host``: resolved once, every candidate
        checked; the first allowed one. Raises ``EgressRefused``."""
        why = self.policy.refusal_of_name(host)
        if why:
            raise EgressRefused(f"not checked: {host} is {why}")
        found = literal(host)
        if found is not None:
            why = self.policy.refusal(found, port)
            if why:
                raise EgressRefused(f"not checked: {found} is {why}")
            return str(found)
        try:
            candidates = await self.resolver(host, port)
        except OSError as exc:
            raise OSError(f"{host} does not resolve") from exc
        allowed: list[str] = []
        first_refusal: str | None = None
        for text in candidates:
            address = ipaddress.ip_address(text.split("%", 1)[0])
            why = self.policy.refusal(address, port)
            if why is None:
                allowed.append(str(address))
            elif first_refusal is None:
                first_refusal = f"not checked: {host} resolves to {address}, {why}"
        if allowed:
            return allowed[0]
        raise EgressRefused(first_refusal or f"not checked: {host} resolves to nothing")


def parse_networks(values: Iterable[str]) -> tuple[Network, ...]:
    """Private networks as typed (``192.168.1.0/24``); anything else is a ``ValueError``."""
    out: list[Network] = []
    for value in values:
        network = ipaddress.ip_network(value.strip(), strict=False)
        if not (network.network_address.is_private and network.broadcast_address.is_private):
            raise ValueError(f"{value} is not a private network")
        if any(
            network.network_address in n or network.broadcast_address in n
            for n, _why in _REFUSED
            if n.version == network.version
        ) or any(network.overlaps(n) for n in LOOPBACK if n.version == network.version):
            raise ValueError(f"{value} includes addresses that are never checked")
        out.append(network)
    return tuple(out)
