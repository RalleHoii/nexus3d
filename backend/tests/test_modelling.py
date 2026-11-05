"""Modelling by hand (ADR 0017): typed relations, connecting in the views, templates,
bulk actions, tags and zones as objects."""

import asyncio
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx2
import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import ValidationError

from nexus3d.assistant import build_assistant
from nexus3d.config import ManualResource, ManualSourceConfig, NexusConfig, ZoneConfig, check_zones
from nexus3d.domain import RelationType
from nexus3d.domain.clock import SystemClock
from nexus3d.llm.openai_compatible import OpenAICompatibleProvider
from nexus3d.main import create_app
from nexus3d.preferences.store import AssistantPreference
from nexus3d.settings import Settings
from nexus3d.sources import declared_relations
from tests.support import SETUP_TOKEN, sign_in

# --- the format ---


def _source(*resources: dict[str, Any], name: str = "lab") -> ManualSourceConfig:
    return ManualSourceConfig.model_validate(
        {"kind": "manual", "name": name, "resources": list(resources)}
    )


def test_hand_resources_declare_four_kinds_of_relations() -> None:
    lab = _source(
        {"name": "router", "type": "device"},
        {"name": "switch", "type": "device", "connects_to": ["router"]},
        {"name": "lan", "type": "network"},
        {"name": "pve", "type": "host", "connects_to": ["switch"], "member_of": ["lan"]},
        {"name": "vm1", "type": "vm", "runs_on": "pve", "depends_on": ["demo/postgres"]},
    )

    relations = {
        (d.from_external_id, d.type, d.to_source, d.to_external_id)
        for d in declared_relations([lab])
    }

    assert relations == {
        ("switch", RelationType.CONNECTS_TO, "lab", "router"),
        ("pve", RelationType.CONNECTS_TO, "lab", "switch"),
        ("pve", RelationType.MEMBER_OF, "lab", "lan"),
        ("vm1", RelationType.RUNS_ON, "lab", "pve"),
        ("vm1", RelationType.DEPENDS_ON, "demo", "postgres"),
    }


def test_an_older_document_still_reads_the_same() -> None:
    old = NexusConfig.model_validate(
        {
            "version": 1,
            "sources": [
                {
                    "kind": "manual",
                    "name": "lab",
                    "resources": [
                        {"name": "a", "type": "host"},
                        {"name": "b", "type": "service", "depends_on": ["a"]},
                    ],
                }
            ],
        }
    )
    resource = old.sources[0].resources[1]  # type: ignore[union-attr]

    assert resource.relations() == [(RelationType.DEPENDS_ON, "a")]
    assert resource.model_dump(exclude_defaults=True) == {
        "name": "b",
        "type": "service",
        "depends_on": ["a"],
    }


@pytest.mark.parametrize(
    ("resource", "problem"),
    [
        ({"name": "a", "type": "vm", "runs_on": "missing"}, "unknown resource"),
        ({"name": "a", "type": "vm", "runs_on": "a"}, "itself"),
        ({"name": "a", "type": "vm", "connects_to": ["x", "x"]}, "unique"),
        ({"name": "a", "type": "vm", "member_of": ["no such"]}, "unknown resource"),
        ({"name": "a", "type": "vm", "runs_on": " bad"}, "reference"),
    ],
)
def test_relations_are_checked_like_dependencies(resource: dict[str, Any], problem: str) -> None:
    with pytest.raises(ValidationError, match=problem):
        _source({"name": "x", "type": "host"}, resource)


def test_tags_are_lowercase_unique_and_bounded() -> None:
    r = ManualResource.model_validate(
        {"name": "a", "type": "host", "tags": [" Prod", "prod", "db"]}
    )
    assert r.tags == ["prod", "db"]
    with pytest.raises(ValidationError, match="tag"):
        ManualResource.model_validate({"name": "a", "type": "host", "tags": ["two words"]})
    with pytest.raises(ValidationError):
        ManualResource.model_validate(
            {"name": "a", "type": "host", "tags": [f"t{i}" for i in range(21)]}
        )


def test_a_networks_subnet_and_vlan_are_written_one_way() -> None:
    lan = ManualResource.model_validate(
        {"name": "lan", "type": "network", "attributes": {"subnet": "192.0.2.7/24", "vlan": "10"}}
    )
    assert lan.attributes == {"subnet": "192.0.2.0/24", "vlan": 10}
    # Anything else stays free text, as before this stage (review finding F3); the
    # console's form checks the two fields when they are entered.
    for other in ({"subnet": "192.0.2.0/33"}, {"vlan": 4095}, {"vlan": "ten"}, {"vlan": True}):
        resource = ManualResource.model_validate(
            {"name": "lan", "type": "network", "attributes": other}
        )
        assert resource.attributes == other


def test_zones_nest_without_cycles() -> None:
    def zones(*items: tuple[str, str | None]) -> list[ZoneConfig]:
        return [ZoneConfig(name=n, parent=p) for n, p in items]

    check_zones(zones(("site", None), ("room", "site"), ("rack", "room")))
    with pytest.raises(ValueError, match="nested in itself"):
        check_zones(zones(("a", "b"), ("b", "a")))
    with pytest.raises(ValueError, match="unknown parent"):
        check_zones(zones(("a", "nowhere")))
    with pytest.raises(ValueError, match="deeper"):
        check_zones(zones(("a", None), ("b", "a"), ("c", "b"), ("d", "c"), ("e", "d")))
    with pytest.raises(ValidationError):
        ZoneConfig(name="a", color="red")


# --- the API ---


@pytest.fixture
def console(tmp_path: Path) -> Iterator[TestClient]:
    config = tmp_path / "nexus.yaml"
    config.write_text(
        "sources: [{name: office, kind: manual, zone: home,"
        " resources: [{name: printer, type: device}]}]"
    )
    settings = Settings.model_validate(
        {
            "database_url": f"sqlite:///{tmp_path / 'n.db'}",
            "sync_interval_seconds": 3600,
            "setup_token": SETUP_TOKEN,
            "egress_loopback": True,  # test sites listen on 127.0.0.1
            "config": config,
            "demo": False,
        }
    )
    with TestClient(create_app(settings, SystemClock())) as client:
        sign_in(client)
        yield client


def _sources(client: TestClient) -> dict[str, dict[str, Any]]:
    return {s["name"]: s for s in client.get("/api/v1/settings").json()["sources"]}


def _resources(client: TestClient, source: str = "inventory") -> dict[str, dict[str, Any]]:
    return {r["name"]: r for r in _sources(client)[source]["resources"]}


def _many(client: TestClient, *resources: dict[str, Any], source: str | None = None) -> None:
    body: dict[str, Any] = {"resources": list(resources)} | ({"source": source} if source else {})
    response = client.post("/api/v1/inventory/manual/many", json=body)
    assert response.status_code == 201, response.text


def _topology_when(client: TestClient, ready: Any) -> dict[str, Any]:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        topology: dict[str, Any] = client.get("/api/v1/topology").json()
        if ready(topology):
            return topology
        time.sleep(0.05)
    raise AssertionError("topology never reached the expected state")


def _edges(topology: dict[str, Any]) -> set[tuple[str, str, str]]:
    names = {r["id"]: r["name"] for r in topology["resources"]}
    return {(names[e["from_id"]], e["type"], names[e["to_id"]]) for e in topology["relations"]}


def test_a_host_with_three_containers_in_one_step(console: TestClient) -> None:
    _many(
        console,
        {"name": "docker-1", "type": "host", "zone": "rack", "tags": ["prod"]},
        *({"name": f"app-{i}", "type": "container", "runs_on": "docker-1"} for i in (1, 2, 3)),
    )

    topology = _topology_when(console, lambda t: len(t["relations"]) == 3)

    assert _edges(topology) == {(f"app-{i}", "runs_on", "docker-1") for i in (1, 2, 3)}
    host = next(r for r in topology["resources"] if r["name"] == "docker-1")
    assert host["tags"] == ["prod"] and host["zone"] == "rack"


def test_several_resources_are_added_all_or_none(console: TestClient) -> None:
    _many(console, {"name": "router", "type": "device"})
    response = console.post(
        "/api/v1/inventory/manual/many",
        json={
            "resources": [
                {"name": "switch", "type": "device"},
                {"name": "router", "type": "device"},
            ]
        },
    )
    assert response.status_code == 409
    response = console.post(
        "/api/v1/inventory/manual/many",
        json={"resources": [{"name": "ap", "type": "device", "connects_to": ["nowhere"]}]},
    )
    assert response.status_code == 422
    assert list(_resources(console)) == ["router"]


def _connect(client: TestClient, **body: Any) -> dict[str, Any]:
    response = client.post("/api/v1/inventory/relations", json=body)
    assert response.status_code == 201, response.text
    result: dict[str, Any] = response.json()
    return result


def test_connecting_stores_the_relation_with_its_start(console: TestClient) -> None:
    _many(
        console,
        {"name": "router", "type": "device"},
        {"name": "switch", "type": "device"},
        {"name": "pve", "type": "host"},
        {"name": "other", "type": "host"},
        {"name": "vm", "type": "vm"},
    )
    base = {"source": "inventory"}
    _connect(
        console, **base, name="switch", type="connects_to", to_source="inventory", to_id="router"
    )
    _connect(console, **base, name="vm", type="runs_on", to_source="inventory", to_id="pve")
    moved = _connect(
        console, **base, name="vm", type="runs_on", to_source="inventory", to_id="other"
    )
    # Into another source, also one the console cannot change: the relation is stored here.
    printer = _connect(
        console, **base, name="switch", type="connects_to", to_source="office", to_id="printer"
    )

    assert moved["replaced"] == "pve"
    assert printer["ref"] == "office/printer" and printer["position"] == 1
    resources = _resources(console)
    assert resources["vm"]["runs_on"] == "other"
    assert resources["switch"]["connects_to"] == ["router", "office/printer"]
    again = console.post(
        "/api/v1/inventory/relations",
        json={
            **base,
            "name": "switch",
            "type": "connects_to",
            "to_source": "inventory",
            "to_id": "router",
        },
    )
    assert again.status_code == 409
    for bad in (
        {"name": "switch", "type": "routes_to", "to_source": "inventory", "to_id": "router"},
        {"name": "switch", "type": "connects_to", "to_source": "inventory", "to_id": "switch"},
    ):
        assert console.post("/api/v1/inventory/relations", json={**base, **bad}).status_code == 422
    # Starting at a resource the console does not manage is refused.
    response = console.post(
        "/api/v1/inventory/relations",
        json={
            "source": "office",
            "name": "printer",
            "type": "connects_to",
            "to_source": "inventory",
            "to_id": "switch",
        },
    )
    assert response.status_code == 404

    topology = _topology_when(console, lambda t: len(t["relations"]) == 3)
    assert _edges(topology) == {
        ("switch", "connects_to", "router"),
        ("switch", "connects_to", "printer"),
        ("vm", "runs_on", "other"),
    }


def test_removing_a_relation_can_be_undone_at_its_place(console: TestClient) -> None:
    _many(
        console,
        {"name": "a", "type": "device"},
        {"name": "b", "type": "device"},
        {"name": "s", "type": "device", "connects_to": ["a", "inventory/b"]},
    )
    query = {
        "source": "inventory",
        "name": "s",
        "type": "connects_to",
        "to_source": "inventory",
        "to_id": "a",
    }
    removed = console.delete("/api/v1/inventory/relations", params=query)
    assert removed.status_code == 200, removed.text
    assert removed.json()["position"] == 0
    assert _resources(console)["s"]["connects_to"] == ["inventory/b"]
    # The explicit form of a name in the same source counts as the same resource.
    assert (
        console.delete("/api/v1/inventory/relations", params={**query, "to_id": "b"}).status_code
        == 200
    )
    assert console.delete("/api/v1/inventory/relations", params=query).status_code == 404

    _connect(console, **{**query, "to_id": "b"}, position=0)
    _connect(console, **query, position=0)
    assert _resources(console)["s"]["connects_to"] == ["a", "b"]


def test_renaming_and_deleting_follow_every_kind_of_relation(console: TestClient) -> None:
    _many(
        console,
        {"name": "pve", "type": "host"},
        {"name": "lan", "type": "network"},
        {"name": "vm", "type": "vm", "runs_on": "pve", "member_of": ["lan"], "depends_on": ["pve"]},
    )
    _many(console, {"name": "app", "type": "service", "runs_on": "inventory/pve"}, source="lab")

    renamed = console.put(
        "/api/v1/inventory/manual/inventory/pve", json={"name": "proxmox", "type": "host"}
    )
    assert renamed.status_code == 200, renamed.text
    assert _resources(console)["vm"]["runs_on"] == "proxmox"
    assert _resources(console)["vm"]["depends_on"] == ["proxmox"]
    assert _resources(console, "lab")["app"]["runs_on"] == "inventory/proxmox"

    deleted = console.delete("/api/v1/inventory/manual/inventory/proxmox").json()
    kinds = sorted((d["source"], d["name"], d["type"]) for d in deleted["dependents"])
    assert kinds == [
        ("inventory", "vm", "depends_on"),
        ("inventory", "vm", "runs_on"),
        ("lab", "app", "runs_on"),
    ]
    assert (
        "runs_on" not in _resources(console)["vm"] or _resources(console)["vm"]["runs_on"] is None
    )

    restored = console.post("/api/v1/inventory/manual/restore", json=deleted)
    assert restored.status_code == 200, restored.text
    assert _resources(console)["vm"]["runs_on"] == "proxmox"
    assert _resources(console, "lab")["app"]["runs_on"] == "inventory/proxmox"


def _batch(client: TestClient, **body: Any) -> dict[str, Any]:
    response = client.post("/api/v1/inventory/batch", json=body)
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


def test_bulk_zone_and_tag_are_undone_exactly(console: TestClient) -> None:
    _many(
        console,
        {"name": "a", "type": "host", "zone": "one"},
        {"name": "b", "type": "host", "tags": ["x"]},
    )
    site = console.post("/api/v1/inventory/websites", json={"url": "http://127.0.0.1:9/"}).json()
    items = [
        {"kind": "manual", "source": "inventory", "name": "a"},
        {"kind": "manual", "source": "inventory", "name": "b"},
        {"kind": "website", "source": site["source"], "name": site["endpoint"]["name"]},
        {"kind": "manual", "source": "office", "name": "printer"},  # nexus.yaml: left out
    ]
    before = _sources(console)

    zone = _batch(console, items=items, action="zone", zone="rack")
    tag = _batch(console, items=items, action="tag", tag="Backup")

    assert zone["changed"] == 3 and tag["changed"] == 3
    assert zone["skipped"] == ["office/printer"]
    resources = _resources(console)
    assert resources["b"]["tags"] == ["x", "backup"]
    assert {resources["a"]["zone"], resources["b"]["zone"]} == {"rack"}
    assert _sources(console)[site["source"]]["endpoints"][0]["zone"] == "rack"

    for undo in (tag["undo"], zone["undo"]):
        assert console.post("/api/v1/inventory/batch/undo", json=undo).status_code == 200
    assert _sources(console) == before


def test_bulk_delete_takes_relations_and_is_undone_exactly(console: TestClient) -> None:
    _many(
        console,
        {"name": "router", "type": "device"},
        {"name": "switch", "type": "device", "connects_to": ["router"]},
        {"name": "ap", "type": "device", "connects_to": ["switch"]},
        {"name": "nas", "type": "host", "connects_to": ["switch"], "depends_on": ["router"]},
    )
    _many(console, {"name": "app", "type": "service", "runs_on": "inventory/nas"}, source="lab")
    before = _sources(console)
    items = [{"kind": "manual", "source": "inventory", "name": n} for n in ("switch", "nas")]

    result = _batch(console, items=items, action="delete")

    assert result["changed"] == 2
    assert list(_resources(console)) == ["router", "ap"]
    assert _resources(console)["ap"].get("connects_to", []) == []
    assert not _resources(console, "lab")["app"].get("runs_on")

    undone = console.post("/api/v1/inventory/batch/undo", json=result["undo"])
    assert undone.status_code == 200, undone.text
    assert _sources(console) == before


def test_bulk_undo_cannot_add_other_references(console: TestClient) -> None:
    _many(console, {"name": "a", "type": "host"}, {"name": "b", "type": "host"})
    result = _batch(
        console, items=[{"kind": "manual", "source": "inventory", "name": "a"}], action="delete"
    )
    undo = result["undo"]
    undo["manual"][0]["dependents"] = [
        {"source": "inventory", "name": "b", "ref": "office/printer", "type": "depends_on"}
    ]
    assert console.post("/api/v1/inventory/batch/undo", json=undo).status_code == 422
    assert list(_resources(console)) == ["b"]


# --- zones ---


def _zones(client: TestClient) -> dict[str, dict[str, Any]]:
    return {z["name"]: z for z in client.get("/api/v1/zones").json()}


def test_a_zone_is_renamed_everywhere_without_breaking_references(console: TestClient) -> None:
    _many(console, {"name": "router", "type": "device", "zone": "home"})
    _many(
        console, {"name": "nas", "type": "host", "connects_to": ["inventory/router"]}, source="lab"
    )
    sources = _sources(console)
    lab = {**sources["lab"], "zone": "home"}
    docker = {"kind": "docker", "name": "server", "url": "http://127.0.0.1:9", "zone": "home"}
    revision = console.get("/api/v1/settings").json()["revision"]
    response = console.put(
        "/api/v1/settings/sources",
        json={"sources": [sources["inventory"], lab, docker], "revision": revision},
    )
    assert response.status_code == 200, response.text
    assert (
        console.post("/api/v1/zones", json={"name": "home", "color": "#5b8def"}).status_code == 201
    )
    assert console.post("/api/v1/zones", json={"name": "rack", "parent": "home"}).status_code == 201
    _topology_when(console, lambda t: len(t["resources"]) >= 3)

    response = console.put(
        "/api/v1/zones",
        json={"name": "home", "zone": {"name": "basement", "color": "#5b8def"}},
    )

    assert response.status_code == 200, response.text
    change = response.json()
    assert change["moved"] == 3  # the router, the lab source, the Docker source
    assert change["kept"] == ["office"]  # nexus.yaml keeps its own zone name
    sources = _sources(console)
    assert sources["inventory"]["resources"][0]["zone"] == "basement"
    assert sources["lab"]["zone"] == "basement" and sources["server"]["zone"] == "basement"
    assert sources["lab"]["resources"][0]["connects_to"] == ["inventory/router"]
    zones = _zones(console)
    assert zones["rack"]["parent"] == "basement"
    assert zones["basement"]["declared"] and zones["basement"]["color"] == "#5b8def"
    assert zones["home"]["fixed"] == ["office"]
    topology = _topology_when(
        console,
        lambda t: {r["name"]: r["zone"] for r in t["resources"]}.get("nas") == "basement",
    )
    assert _edges(topology) == {("nas", "connects_to", "router")}


def test_a_zone_is_deleted_only_when_empty_or_into_another(console: TestClient) -> None:
    _many(console, {"name": "a", "type": "host", "zone": "old"}, {"name": "b", "type": "host"})
    assert (
        console.post("/api/v1/zones", json={"name": "old", "description": "to go"}).status_code
        == 201
    )
    assert console.post("/api/v1/zones", json={"name": "child", "parent": "old"}).status_code == 201
    assert console.post("/api/v1/zones", json={"name": "old"}).status_code == 409

    assert console.delete("/api/v1/zones", params={"name": "old"}).status_code == 409
    response = console.delete("/api/v1/zones", params={"name": "old", "move_to": "new"})

    assert response.status_code == 200, response.text
    assert response.json()["zone"] == {
        "name": "old",
        "color": None,
        "description": "to go",
        "parent": None,
    }
    assert response.json()["moved"] == 1
    assert _resources(console)["a"]["zone"] == "new"
    assert _zones(console)["child"]["parent"] is None
    assert console.delete("/api/v1/zones", params={"name": "child"}).status_code == 200
    assert console.delete("/api/v1/zones", params={"name": "child"}).status_code == 404


def test_renaming_into_a_used_zone_is_refused(console: TestClient) -> None:
    _many(
        console,
        {"name": "a", "type": "host", "zone": "one"},
        {"name": "b", "type": "host", "zone": "two"},
    )
    response = console.put("/api/v1/zones", json={"name": "one", "zone": {"name": "two"}})
    assert response.status_code == 409
    assert _resources(console)["a"]["zone"] == "one"


def test_zones_and_relations_survive_export_and_import(console: TestClient) -> None:
    _many(
        console,
        {"name": "pve", "type": "host", "zone": "rack", "tags": ["prod"]},
        {"name": "lan", "type": "network", "attributes": {"subnet": "192.0.2.0/24", "vlan": 20}},
        {"name": "vm", "type": "vm", "runs_on": "pve", "member_of": ["lan"]},
    )
    console.post("/api/v1/zones", json={"name": "site", "color": "#8a7fd1"})
    console.post("/api/v1/zones", json={"name": "rack", "parent": "site"})
    exported = console.get("/api/v1/settings/export").text
    document = yaml.safe_load(exported)
    assert document["zones"] == [
        {"name": "site", "color": "#8a7fd1"},
        {"name": "rack", "parent": "site"},
    ]
    before = (_sources(console), _zones(console))

    preview = console.post(
        "/api/v1/settings/import/preview", json={"content": "version: 1\n", "mode": "replace"}
    ).json()
    assert "zones: +0 ~0 -2" in preview["settings"]
    assert (
        console.post(
            "/api/v1/settings/import", json={"content": "version: 1\n", "mode": "replace"}
        ).status_code
        == 200
    )
    assert [n for n, z in _zones(console).items() if z["declared"]] == []
    response = console.post(
        "/api/v1/settings/import", json={"content": exported, "mode": "replace"}
    )

    assert response.status_code == 200, response.text
    assert (_sources(console), _zones(console)) == before


# --- AI provider presets (ADR 0019) ---


def test_zero_data_retention_is_only_for_openrouter() -> None:
    AssistantPreference(
        provider="openai-compatible",
        base_url="https://openrouter.ai/api/v1",
        model="some/model",
        preset="openrouter",
        require_zdr=True,
    )
    with pytest.raises(ValidationError, match="OpenRouter"):
        AssistantPreference(
            provider="openai-compatible",
            base_url="https://openrouter.ai.example/api/v1",
            model="m",
            require_zdr=True,
        )
    with pytest.raises(ValueError, match="OpenRouter"):
        OpenAICompatibleProvider("https://api.openai.com/v1", "m", require_zdr=True)


def test_zero_data_retention_is_sent_with_every_request() -> None:
    bodies: list[bytes] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        bodies.append(request.content)
        return httpx2.Response(
            200,
            json={
                "choices": [
                    {"message": {"role": "assistant", "content": "{}"}, "finish_reason": "stop"}
                ]
            },
        )

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(answer))
    provider = OpenAICompatibleProvider(
        "https://openrouter.ai/api/v1", "m", "k", http_client=client, require_zdr=True
    )
    conversation = provider.start("system", [], {"type": "object"})
    asyncio.run(conversation.send(text="hi"))

    assert b'"provider":{"zdr":true}' in bodies[0].replace(b" ", b"")
    assert provider.disclosure.zero_retention is True


def test_the_console_stores_a_preset_and_zero_retention(console: TestClient) -> None:
    body = {
        "provider": "openai-compatible",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "some/model",
        "preset": "openrouter",
        "require_zdr": True,
        "api_key": "fake-key-for-tests-123",
    }
    response = console.put("/api/v1/settings/assistant", json=body)

    assert response.status_code == 200, response.text
    assistant = response.json()["assistant"]
    assert (assistant["preset"], assistant["require_zdr"]) == ("openrouter", True)
    assert console.get("/api/v1/diagnoses/assistant").json()["zero_retention"] is True
    exported = yaml.safe_load(console.get("/api/v1/settings/export").text)
    assert exported["settings"]["assistant"]["require_zdr"] is True
    wrong = {**body, "base_url": "https://api.mistral.ai/v1"}
    assert console.put("/api/v1/settings/assistant", json=wrong).status_code == 422


def test_a_zone_named_only_by_resources_can_get_a_child(console: TestClient) -> None:
    _many(console, {"name": "a", "type": "host", "zone": "site"})
    response = console.post("/api/v1/zones", json={"name": "rack", "parent": "site"})
    assert response.status_code == 201, response.text
    zones = _zones(console)
    assert zones["site"]["declared"] and zones["rack"]["parent"] == "site"
    response = console.put(
        "/api/v1/zones", json={"name": "rack", "zone": {"name": "rack", "parent": "rack"}}
    )
    assert response.status_code == 422


def test_the_operator_can_require_zero_retention_only_for_openrouter(tmp_path: Path) -> None:
    base = {
        "database_url": f"sqlite:///{tmp_path / 'z.db'}",
        "llm_provider": "openai-compatible",
        "llm_model": "m",
        "llm_require_zdr": True,
    }
    settings = Settings.model_validate({**base, "llm_base_url": "https://openrouter.ai/api/v1"})
    provider = build_assistant(settings)
    assert provider is not None and provider.disclosure.zero_retention
    with pytest.raises(ValidationError, match="OpenRouter"):
        Settings.model_validate({**base, "llm_base_url": "http://127.0.0.1:11434/v1"})
