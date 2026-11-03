"""A Docker host on its Proxmox guest is one resource (homelab test 2026-11-03): the
identity from Proxmox, Docker's signals and details added; two records inside, one
entry in the list, the city, search, incidents and alerts. Down when Proxmox reports
the guest stopped, degraded when the guest runs and Docker cannot be read; undone
with ``merged: false``."""

import uuid
from datetime import timedelta

from sqlalchemy import select

from nexus3d.alerts.engine import Inventory, Scope, incident_conditions
from nexus3d.alerts.engine import evaluate as evaluate_alerts
from nexus3d.config import DockerSourceConfig, ProxmoxSourceConfig
from nexus3d.connectors.base import (
    InventorySnapshot,
    RelationRecord,
    ResourceRecord,
    StatusObservation,
)
from nexus3d.db import SessionFactory, transaction
from nexus3d.domain import IncidentState, RelationType, ResourceType, Status
from nexus3d.domain.clock import FixedClock
from nexus3d.incidents import queries as incidents
from nexus3d.incidents.detection import evaluate
from nexus3d.inventory.models import ResourceRow
from nexus3d.inventory.queries import current_state, get_resource, get_topology, list_resources
from nexus3d.inventory.sync import apply_declared_relations, apply_sync, ensure_source
from nexus3d.sources import declared_relations

DOCKER = DockerSourceConfig(
    kind="docker", name="docker-mgmt01", url="http://192.0.2.31:2375", runs_on="pve/lxc/100"
)
PVE = ProxmoxSourceConfig(
    kind="proxmox", name="pve", url="https://192.0.2.10:8006", token_id="nexus@pve!read"
)
PVE_SNAPSHOT = InventorySnapshot(
    resources=[
        ResourceRecord("node/srv01", ResourceType.HOST, "srv01"),
        ResourceRecord("lxc/100", ResourceType.VM, "mgmt01", attributes={"cores": 2}),
    ],
    relations=[RelationRecord("lxc/100", "node/srv01", RelationType.RUNS_ON)],
)
DOCKER_SNAPSHOT = InventorySnapshot(
    resources=[
        ResourceRecord("host", ResourceType.HOST, "mgmt01", attributes={"docker": "27.3.1"}),
        ResourceRecord("container:sonarr", ResourceType.CONTAINER, "sonarr"),
        ResourceRecord("container:radarr", ResourceType.CONTAINER, "radarr"),
        ResourceRecord("network:media", ResourceType.NETWORK, "media"),
    ],
    relations=[
        RelationRecord("container:sonarr", "host", RelationType.RUNS_ON),
        RelationRecord("container:radarr", "host", RelationType.RUNS_ON),
        RelationRecord("network:media", "host", RelationType.RUNS_ON),
    ],
)


def _step(
    factory: SessionFactory,
    clock: FixedClock,
    *,
    guest: Status = Status.HEALTHY,
    docker: bool = True,
    config: DockerSourceConfig = DOCKER,
) -> None:
    """One round: Proxmox reports the guest as ``guest``; Docker is read if ``docker``."""
    now = clock.now()
    with transaction(factory) as session:
        reads = [("pve", PVE_SNAPSHOT, {"lxc/100": guest})]
        if docker:
            reads.append(("docker-mgmt01", DOCKER_SNAPSHOT, {}))
        for name, snapshot, statuses in reads:
            source = ensure_source(session, name, "fake", now)
            observations = [
                StatusObservation(
                    r.external_id, "state", statuses.get(r.external_id, Status.HEALTHY), now, 60
                )
                for r in snapshot.resources
                if r.type is not ResourceType.NETWORK
            ]
            apply_sync(session, source, snapshot, observations, now)
        apply_declared_relations(session, declared_relations([PVE, config]))
        evaluate(session, now)
    clock.set(now + timedelta(seconds=30))


def _ids(factory: SessionFactory) -> dict[str, uuid.UUID]:
    with factory() as session:
        return {r.external_id: r.id for r in session.scalars(select(ResourceRow))}


def test_one_resource_in_the_list_the_city_and_search(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _step(session_factory, clock)
    ids = _ids(session_factory)
    with session_factory() as session:
        topology = get_topology(session, clock.now())
        listed = list_resources(session, clock.now(), limit=100).items
        guest = get_resource(session, ids["lxc/100"], clock.now())
        part = get_resource(session, ids["host"], clock.now())
    names = sorted(r.name for r in topology.resources)
    assert names == ["media", "mgmt01", "radarr", "sonarr", "srv01"]  # no "mgmt01" twice
    assert sorted(r.name for r in listed) == names
    assert part is None

    assert guest is not None
    assert [(p.external_id, p.type) for p in guest.parts] == [("host", ResourceType.HOST)]
    # Identity from Proxmox, Docker's details added.
    assert guest.type is ResourceType.VM
    assert guest.attributes == {"cores": 2, "docker": "27.3.1", "containers": 2, "networks": 1}
    assert {(s.signal, s.part_id) for s in guest.signals} == {
        ("state", None),
        ("state", ids["host"]),
    }
    # The containers run on the guest itself.
    runs_on = {(r.from_id, r.to_id) for r in topology.relations if r.type is RelationType.RUNS_ON}
    assert (ids["container:sonarr"], ids["lxc/100"]) in runs_on
    assert (ids["lxc/100"], ids["node/srv01"]) in runs_on
    assert not any(ids["host"] in pair for pair in runs_on)
    assert {r.from_id for r in guest.relations_in} >= {ids["container:sonarr"]}


def test_down_when_the_guest_stops_degraded_when_docker_cannot_be_read(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _step(session_factory, clock)
    ids = _ids(session_factory)

    def status() -> Status:
        with session_factory() as session:
            view = get_resource(session, ids["lxc/100"], clock.now())
            assert view is not None
            return view.status

    assert status() is Status.HEALTHY
    for _ in range(3):  # Docker unreadable until its reading is stale
        _step(session_factory, clock, docker=False)
    assert status() is Status.DEGRADED
    with session_factory() as session:
        view = get_resource(session, ids["lxc/100"], clock.now())
        assert view is not None
        assert not view.stale  # Proxmox still reads it
        assert "Docker on it cannot be read" in {s.detail for s in view.signals}
    _step(session_factory, clock, guest=Status.DOWN, docker=False)
    assert status() is Status.DOWN


def test_incidents_and_alerts_name_it_once(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _step(session_factory, clock)
    _step(session_factory, clock, guest=Status.DOWN, docker=False)
    for _ in range(2):
        _step(session_factory, clock, guest=Status.DOWN, docker=False)
    ids = _ids(session_factory)
    with session_factory() as session:
        [incident] = incidents.list_incidents(session, state=IncidentState.OPEN)
        detail = incidents.get_incident(session, incident.id)
        assert detail is not None
        members = {m.resource_id for m in detail.members}
        assert ids["lxc/100"] in members
        assert ids["host"] not in members
        assert incident.title.startswith("mgmt01 down")
        state = current_state(session, clock.now())
        assert ids["host"] not in state
        resources = {r.id: r for r in session.scalars(select(ResourceRow)) if r.id != ids["host"]}
        conditions = incident_conditions(session, Scope({}, {}), Inventory(resources, {}))
        assert len(conditions) == 1
        evaluate_alerts(session, clock.now(), {})  # the part is no resource of its own


def test_merged_false_keeps_two_and_undoes_it(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _step(session_factory, clock)
    apart = DOCKER.model_copy(update={"merged": False})
    _step(session_factory, clock, config=apart)
    with session_factory() as session:
        names = sorted(r.name for r in get_topology(session, clock.now()).resources)
        assert names.count("mgmt01") == 2
        host = next(r for r in session.scalars(select(ResourceRow)) if r.external_id == "host")
        assert host.merged_into is None
    _step(session_factory, clock)  # and back
    with session_factory() as session:
        names = sorted(r.name for r in get_topology(session, clock.now()).resources)
        assert names.count("mgmt01") == 1


def test_a_part_of_something_removed_is_shown_on_its_own(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _step(session_factory, clock)
    now = clock.now()
    with transaction(session_factory) as session:
        guest = next(r for r in session.scalars(select(ResourceRow)) if r.external_id == "lxc/100")
        guest.removed_at = now
    with session_factory() as session:
        names = sorted(r.name for r in get_topology(session, now).resources)
    assert names.count("mgmt01") == 1  # the Docker host, no longer hidden
