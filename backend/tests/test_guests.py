"""A Docker host that is a guest of another source (homelab feedback, ADR 0017
addendum): the LXC of the Proxmox source and the Docker source on it are one chain,
container -> Docker host -> LXC -> node, so a failing node reaches the containers.
And the zone a source's resources get by default."""

from datetime import timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from nexus3d.config import (
    AgentSourceConfig,
    DockerSourceConfig,
    ManualSourceConfig,
    ProbeSourceConfig,
    ProxmoxSourceConfig,
)
from nexus3d.connectors.base import (
    InventorySnapshot,
    RelationRecord,
    ResourceRecord,
    StatusObservation,
)
from nexus3d.db import SessionFactory, transaction
from nexus3d.domain import IncidentState, RelationType, ResourceType, Status
from nexus3d.domain.clock import FixedClock
from nexus3d.incidents import queries
from nexus3d.incidents.detection import evaluate
from nexus3d.inventory.models import RelationRow, ResourceRow
from nexus3d.inventory.sync import apply_declared_relations, apply_sync, ensure_source
from nexus3d.sources import declared_relations, with_default_zones

DOCKER = DockerSourceConfig(
    kind="docker", name="docker-mgmt01", url="http://192.0.2.31:2375", runs_on="pve/lxc/100"
)
PVE = ProxmoxSourceConfig(
    kind="proxmox", name="pve", url="https://192.0.2.10:8006", token_id="nexus@pve!read"
)

PVE_SNAPSHOT = InventorySnapshot(
    resources=[
        ResourceRecord("node/srv01", ResourceType.HOST, "srv01"),
        ResourceRecord("lxc/100", ResourceType.CONTAINER, "mgmt01"),
    ],
    relations=[RelationRecord("lxc/100", "node/srv01", RelationType.RUNS_ON)],
)
DOCKER_SNAPSHOT = InventorySnapshot(
    resources=[
        ResourceRecord("host", ResourceType.HOST, "mgmt01"),
        ResourceRecord("container:sonarr", ResourceType.CONTAINER, "sonarr"),
        ResourceRecord("container:radarr", ResourceType.CONTAINER, "radarr"),
    ],
    relations=[
        RelationRecord("container:sonarr", "host", RelationType.RUNS_ON),
        RelationRecord("container:radarr", "host", RelationType.RUNS_ON),
    ],
)


def _step(
    factory: SessionFactory,
    clock: FixedClock,
    pve: dict[str, Status],
    docker: dict[str, Status],
    config: DockerSourceConfig = DOCKER,
) -> None:
    now = clock.now()
    with transaction(factory) as session:
        for name, snapshot, statuses in (
            ("pve", PVE_SNAPSHOT, pve),
            ("docker-mgmt01", DOCKER_SNAPSHOT, docker),
        ):
            source = ensure_source(session, name, "fake", now)
            observations = [
                StatusObservation(
                    r.external_id, "state", statuses.get(r.external_id, Status.HEALTHY), now, 120
                )
                for r in snapshot.resources
            ]
            apply_sync(session, source, snapshot, observations, now)
        apply_declared_relations(session, declared_relations([PVE, config]))
        evaluate(session, now)
    clock.set(now + timedelta(seconds=10))


def _ids(factory: SessionFactory) -> dict[str, str]:
    with factory() as session:
        return {
            f"{r.name}:{r.external_id}": str(r.id) for r in session.scalars(select(ResourceRow))
        }


def test_the_docker_host_runs_on_its_guest_across_sources(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _step(session_factory, clock, {}, {})
    ids = _ids(session_factory)
    with session_factory() as session:
        edges = {(str(r.from_id), str(r.to_id), r.type) for r in session.query(RelationRow)}
    assert (ids["mgmt01:host"], ids["mgmt01:lxc/100"], RelationType.RUNS_ON) in edges


def test_a_failing_node_is_the_origin_and_reaches_the_containers(
    session_factory: SessionFactory, clock: FixedClock
) -> None:
    _step(session_factory, clock, {}, {})
    # The node goes down: its LXC with it, and Docker on it cannot be read.
    _step(
        session_factory,
        clock,
        {"node/srv01": Status.DOWN, "lxc/100": Status.DOWN},
        {"host": Status.DOWN, "container:sonarr": Status.DOWN, "container:radarr": Status.DOWN},
    )
    ids = _ids(session_factory)
    with session_factory() as session:
        [incident] = queries.list_incidents(session, state=IncidentState.OPEN)
        assert str(incident.suspected_origin_id) == ids["srv01:node/srv01"]
        detail = queries.get_incident(session, incident.id)
        assert detail is not None
        assert {m.resource_name for m in detail.members} == {"srv01", "mgmt01", "sonarr", "radarr"}


@pytest.mark.parametrize("merged", [True, False])
def test_a_failing_node_shows_the_containers_as_possibly_impacted(
    session_factory: SessionFactory, clock: FixedClock, merged: bool
) -> None:
    config = DOCKER.model_copy(update={"merged": merged})
    _step(session_factory, clock, {}, {}, config)
    _step(session_factory, clock, {"node/srv01": Status.DOWN}, {}, config)
    ids = _ids(session_factory)
    with session_factory() as session:
        [incident] = queries.list_incidents(session, state=IncidentState.OPEN)
        detail = queries.get_incident(session, incident.id)
        assert detail is not None
        impacted = {str(i) for i in detail.impacted_ids}
    assert {
        ids["sonarr:container:sonarr"],
        ids["radarr:container:radarr"],
        ids["mgmt01:lxc/100"],
    } <= impacted
    # One resource with its guest (homelab test 2026-11-03), unless kept apart.
    assert (ids["mgmt01:host"] in impacted) is not merged


def test_runs_on_must_name_another_source() -> None:
    with pytest.raises(ValidationError):
        DockerSourceConfig(kind="docker", name="d", url="http://192.0.2.1:2375", runs_on="d/host")
    with pytest.raises(ValidationError):
        DockerSourceConfig(kind="docker", name="d", url="http://192.0.2.1:2375", runs_on="lxc 100")
    with pytest.raises(ValidationError):
        AgentSourceConfig(kind="agent", name="a", runs_on="pve/lxc/1‮00")
    assert (
        AgentSourceConfig(kind="agent", name="a", runs_on="pve/qemu/101").runs_on == "pve/qemu/101"
    )


def test_zones_by_default() -> None:
    probe = ProbeSourceConfig.model_validate(
        {
            "kind": "probe",
            "name": "websites",
            "endpoints": [{"name": "w", "url": "https://w.example/"}],
        }
    )
    manual = ManualSourceConfig(kind="manual", name="inventory")
    plain = DockerSourceConfig(kind="docker", name="docker-proxy01", url="http://192.0.2.32:2375")
    chosen = plain.model_copy(update={"name": "docker-lab", "zone": "lab"})
    zones = {
        s.name: s.zone for s in with_default_zones([PVE, DOCKER, plain, chosen, probe, manual])
    }
    assert zones == {
        "pve": "pve",  # its own name
        "docker-mgmt01": "pve",  # the zone of what it runs on
        "docker-proxy01": "docker-proxy01",
        "docker-lab": "lab",  # a chosen zone is never replaced
        "websites": "websites",
        "inventory": None,  # by hand: each resource has its own
    }
    # The guest's source has a zone: the Docker host follows it.
    racked = PVE.model_copy(update={"zone": "rack"})
    assert {s.name: s.zone for s in with_default_zones([racked, DOCKER])}["docker-mgmt01"] == "rack"
    # Running on each other: no endless loop.
    a = DockerSourceConfig(kind="docker", name="a", url="http://192.0.2.1:2375", runs_on="b/host")
    b = DockerSourceConfig(kind="docker", name="b", url="http://192.0.2.2:2375", runs_on="a/host")
    assert {s.name: s.zone for s in with_default_zones([a, b])} == {"a": "b", "b": "a"}
