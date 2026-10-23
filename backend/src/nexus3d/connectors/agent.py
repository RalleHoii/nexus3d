"""A server read through a Nexus3d agent: its Docker host (ADR 0025) and the devices
around it (ADR 0027).

Discovery adds to the Docker inventory and never breaks it: when the agent does not
offer the operation, cannot read its host or sends something unusable, the containers
are still read and the devices already known stay for their retention time.
"""

import logging
from collections.abc import Callable, Collection
from typing import ClassVar

from nexus3d.connectors.base import InventorySnapshot, RelationRecord, ResourceRecord
from nexus3d.connectors.discovery import Known, Neighbourhood, parse_report
from nexus3d.connectors.docker import HOST_ID, DockerConnector, DockerOps
from nexus3d.domain import RelationType, ResourceType
from nexus3d.domain.clock import Clock

log = logging.getLogger(__name__)

NEIGHBOURS = "neighbours"
TRANSIENT = ("device:", "lan:")
"""Found on the LAN: deleted once they are no longer shown (anyone there can invent
them, so they are not kept as history)."""
DISCOVERED = "neighbour table"
"""The ``discovered`` attribute of every device found this way."""


def device_id(mac: str) -> str:
    return f"device:{mac}"


def lan_id(subnet: str) -> str:
    return f"lan:{subnet}"


class AgentConnector(DockerConnector):
    kind: ClassVar[str] = "docker"
    """The same kind as before discovery: the stored source keeps its resources."""

    def __init__(
        self,
        source: str,
        clock: Clock,
        ops: DockerOps,
        *,
        neighbourhood: Neighbourhood,
        offers: Callable[[str], bool],
        discovery: bool = True,
        excluded: Collection[str] = (),
        zone: str | None = None,
        ttl_seconds: int = 180,
    ) -> None:
        super().__init__(None, clock, zone=zone, ttl_seconds=ttl_seconds, ops=ops)
        self._source = source
        self._agent = ops
        self._hood = neighbourhood
        self._offers = offers
        self._discovery = discovery
        self._excluded = frozenset(excluded)

    async def sync_resources(self) -> InventorySnapshot:
        snapshot = await super().sync_resources()
        active = self._discovery and self._offers(NEIGHBOURS)
        # Every sync, whatever the agent answers: exclusions and "off" apply at once.
        self._hood.configure(self._source, active=active, excluded=self._excluded)
        if not active:
            return InventorySnapshot(snapshot.resources, snapshot.relations, TRANSIENT)
        now = self._clock.now()
        try:
            status, body = await self._agent.call(NEIGHBOURS)
            if not 200 <= status < 300:
                raise ValueError(f"status {status}")
            report = parse_report(body)
        except (ConnectionError, TimeoutError, ValueError, RecursionError) as exc:
            log.warning("discovery on %s failed (%s)", self._source, type(exc).__name__)
            self._hood.failed(self._source)
        else:
            self._hood.record(self._source, report, self._subnets, now)
        resources = list(snapshot.resources)
        relations = list(snapshot.relations)
        lans = {subnet for subnet, _ in self._hood.lans(self._source)}
        for subnet, interface in self._hood.lans(self._source):
            resources.append(
                ResourceRecord(
                    lan_id(subnet),
                    ResourceType.NETWORK,
                    subnet,
                    self._zone,
                    {"subnet": subnet, "interface": interface, "discovered": DISCOVERED},
                )
            )
            relations.append(RelationRecord(HOST_ID, lan_id(subnet), RelationType.MEMBER_OF))
        for known in self._hood.devices(self._source, now):
            resources.append(self._device(known))
            relations.extend(
                RelationRecord(device_id(known.sighting.mac), lan_id(s), RelationType.MEMBER_OF)
                for s in known.sighting.subnets
                if s in lans
            )
        return InventorySnapshot(resources=resources, relations=relations, transient=TRANSIENT)

    def _device(self, known: Known) -> ResourceRecord:
        s = known.sighting
        attributes: dict[str, str] = {
            "mac": s.mac,
            "addresses": ", ".join(s.addresses),
            "last_seen": known.last_seen.strftime("%Y-%m-%dT%H:%MZ"),
            "discovered": DISCOVERED,
        }
        if s.name:
            attributes["name_from"] = "reverse DNS"
        return ResourceRecord(
            device_id(s.mac), ResourceType.DEVICE, s.name or s.addresses[0], self._zone, attributes
        )
