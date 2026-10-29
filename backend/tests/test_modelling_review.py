"""Findings of the independent review of stage 2a (ADR 0017, ADR 0019), one test each."""

import gc
import json
import sqlite3
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from nexus3d.config import ManualResource, NexusConfig
from nexus3d.domain.clock import SystemClock
from nexus3d.main import create_app
from nexus3d.preferences.store import Preferences
from nexus3d.settings import Settings
from tests.support import SETUP_TOKEN, sign_in


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "n.db"


@pytest.fixture
def console(tmp_path: Path, db: Path) -> Iterator[TestClient]:
    config = tmp_path / "nexus.yaml"
    config.write_text(
        "sources: [{name: office, kind: manual, zone: home,"
        " resources: [{name: printer, type: device}]}]"
    )
    settings = Settings.model_validate(
        {
            "database_url": f"sqlite:///{db}",
            "sync_interval_seconds": 3600,
            "setup_token": SETUP_TOKEN,
            "config": config,
            "demo": False,
        }
    )
    app = create_app(settings, SystemClock())
    with TestClient(app, raise_server_exceptions=False) as client:
        sign_in(client)
        yield client


def _stored_reloads(db: Path) -> bool:
    """The stored settings read back in full: nothing is dropped at the next start."""
    con = sqlite3.connect(db)
    try:
        row = con.execute("select value from app_settings where key='preferences'").fetchone()
    finally:
        con.close()
    try:
        Preferences.model_validate_json(row[0])
    except ValueError:
        return False
    return True


def _sources(client: TestClient) -> dict[str, dict[str, Any]]:
    return {s["name"]: s for s in client.get("/api/v1/settings").json()["sources"]}


def _many(client: TestClient, *resources: dict[str, Any], source: str = "inventory") -> None:
    response = client.post(
        "/api/v1/inventory/manual/many", json={"resources": list(resources), "source": source}
    )
    assert response.status_code == 201, response.text


# F1: changes made with model_copy were stored without validation, and the next load
# dropped the whole source.


def test_a_relation_to_an_invalid_reference_is_refused(console: TestClient, db: Path) -> None:
    _many(console, {"name": "a", "type": "host"})
    response = console.post(
        "/api/v1/inventory/relations",
        json={
            "source": "inventory",
            "name": "a",
            "type": "connects_to",
            "to_source": "demo",
            "to_id": "x\n<img src=x onerror=alert(1)>",
        },
    )
    assert response.status_code == 422
    assert _stored_reloads(db) and "a" in {
        r["name"] for r in _sources(console)["inventory"]["resources"]
    }


def test_the_bounds_hold_for_every_way_of_changing(console: TestClient, db: Path) -> None:
    _many(console, {"name": "a", "type": "host", "tags": [f"t{i}" for i in range(20)]})
    codes = []
    for i in range(51):
        codes.append(
            console.post(
                "/api/v1/inventory/relations",
                json={
                    "source": "inventory",
                    "name": "a",
                    "type": "depends_on",
                    "to_source": "demo",
                    "to_id": f"x{i}",
                },
            ).status_code
        )
    assert codes[:50] == [201] * 50 and codes[50] == 422
    tag = console.post(
        "/api/v1/inventory/batch",
        json={
            "items": [{"kind": "manual", "source": "inventory", "name": "a"}],
            "action": "tag",
            "tag": "t20",
        },
    )
    assert tag.status_code == 422
    for k in range(10):
        _many(console, *({"name": f"r{k}-{i}", "type": "host"} for i in range(100)), source="big")
    extra = console.post(
        "/api/v1/inventory/manual/many",
        json={"source": "big", "resources": [{"name": "extra", "type": "host"}]},
    )
    assert extra.status_code == 422
    assert _stored_reloads(db)


def test_a_website_rename_that_breaks_a_reference_is_refused(console: TestClient, db: Path) -> None:
    site = console.post(
        "/api/v1/inventory/websites", json={"url": "https://shop.example/", "name": "shop"}
    )
    assert site.status_code == 201
    _many(console, {"name": "a", "type": "service", "connects_to": ["websites/site:shop"]})
    response = console.put(
        "/api/v1/inventory/websites/websites/shop",
        json={"name": "s" * 200, "url": "https://shop.example/"},
    )
    assert response.status_code == 422
    assert _stored_reloads(db) and set(_sources(console)) == {"websites", "inventory"}


# F2: the zone to move resources to was not checked.


def test_a_zone_cannot_be_moved_into_an_invalid_name(console: TestClient, db: Path) -> None:
    _many(console, {"name": "a", "type": "host", "zone": "old"})
    response = console.delete("/api/v1/zones", params={"name": "old", "move_to": "evil‮zone\n<b>"})
    assert response.status_code == 422
    assert _stored_reloads(db) and _sources(console)["inventory"]["resources"][0]["zone"] == "old"


# F3: free-form `vlan` and `subnet` attributes that were valid before must stay valid.


def test_older_free_form_vlan_and_subnet_attributes_still_read() -> None:
    for attributes in ({"vlan": "mgmt"}, {"subnet": "dmz"}):
        for type_ in ("host", "network"):
            r = ManualResource.model_validate(
                {"name": "a", "type": type_, "attributes": attributes}
            )
            assert r.attributes == attributes
    lan = ManualResource.model_validate(
        {"name": "lan", "type": "network", "attributes": {"subnet": "192.0.2.9/24", "vlan": "10"}}
    )
    assert lan.attributes == {"subnet": "192.0.2.0/24", "vlan": 10}
    host = ManualResource.model_validate(
        {"name": "a", "type": "host", "attributes": {"vlan": "10"}}
    )
    assert host.attributes == {"vlan": "10"}  # only networks are normalised


# F4: an export after saving the AI panel must still read on the previous version.


def test_the_preset_label_is_not_exported(console: TestClient) -> None:
    body = {"provider": "none", "preset": "none", "require_zdr": False}
    assert console.put("/api/v1/settings/assistant", json=body).status_code == 200
    exported = yaml.safe_load(console.get("/api/v1/settings/export").text)
    assert "preset" not in exported["settings"]["assistant"]


# F6: a resource with more than 1000 references to it.


def test_a_much_used_resource_is_deleted_and_restored(console: TestClient) -> None:
    _many(console, {"name": "hub", "type": "device"}, source="core")
    for k in range(11):
        _many(
            console,
            *(
                {"name": f"n{k}-{i}", "type": "host", "connects_to": ["core/hub"]}
                for i in range(100)
            ),
            source=f"s{k % 2}",
        )
    deleted = console.delete("/api/v1/inventory/manual/core/hub")
    assert deleted.status_code == 200, deleted.text[:200]
    assert console.post("/api/v1/inventory/manual/restore", json=deleted.json()).status_code == 200
    batch = console.post(
        "/api/v1/inventory/batch",
        json={"items": [{"kind": "manual", "source": "core", "name": "hub"}], "action": "delete"},
    )
    undo = console.post("/api/v1/inventory/batch/undo", json=batch.json()["undo"])
    assert undo.status_code == 200, undo.text[:200]
    assert _sources(console)["s0"]["resources"][0]["connects_to"] == ["core/hub"]


# F7: an item skipped by undo must not get references back.


def test_undo_leaves_references_alone_for_a_skipped_item(console: TestClient) -> None:
    _many(
        console,
        {"name": "a", "type": "host"},
        {"name": "b", "type": "service", "depends_on": ["a"]},
        source="s1",
    )
    batch = console.post(
        "/api/v1/inventory/batch",
        json={"items": [{"kind": "manual", "source": "s1", "name": "a"}], "action": "delete"},
    )
    added = console.post(
        "/api/v1/inventory/manual",
        json={"source": "s1", "resource": {"name": "a", "type": "database"}},
    )
    assert added.status_code == 201
    undo = console.post("/api/v1/inventory/batch/undo", json=batch.json()["undo"])
    assert undo.json()["skipped"] == ["s1/a"]
    b = {x["name"]: x for x in _sources(console)["s1"]["resources"]}["b"]
    assert b.get("depends_on", []) == []


# F8: undo of a large delete was quadratic.


def test_undo_of_a_large_delete_is_fast(console: TestClient) -> None:
    for k in range(5):
        for j in range(10):
            _many(
                console,
                *({"name": f"r{j}-{i}", "type": "host"} for i in range(100)),
                source=f"p{k}",
            )
    items = [
        {"kind": "manual", "source": f"p{k}", "name": f"r{j}-{i}"}
        for k in range(5)
        for j in range(2)
        for i in range(100)
    ]
    batch = console.post("/api/v1/inventory/batch", json={"items": items, "action": "delete"})
    # What earlier tests left on the heap (see STATUS, known issues) is frozen, so the
    # garbage collector times the undo, not them; the limit stays.
    gc.collect()
    gc.freeze()
    try:
        started = time.monotonic()
        undo = console.post("/api/v1/inventory/batch/undo", json=batch.json()["undo"])
        elapsed = time.monotonic() - started
    finally:
        gc.unfreeze()
    assert undo.status_code == 200
    assert elapsed < 4, f"undo of 1000 of 5000 took {elapsed:.1f} s"  # 9.9 s before


# F9: bad query parameters got 500.


def test_removing_a_relation_with_bad_parameters_is_refused(console: TestClient) -> None:
    _many(console, {"name": "a", "type": "host"})
    base = {
        "source": "inventory",
        "name": "a",
        "type": "depends_on",
        "to_source": "inventory",
        "to_id": "x",
    }
    for key, value in (
        ("to_id", "x" * 300),
        ("name", ""),
        ("name", "n" * 101),
        ("type", "routes_to"),
    ):
        response = console.delete("/api/v1/inventory/relations", params={**base, key: value})
        assert response.status_code == 422, (key, response.status_code)


# F13: a restored source returns to its place in the list.


def test_restoring_the_last_website_keeps_the_source_order(console: TestClient) -> None:
    assert (
        console.post(
            "/api/v1/inventory/websites", json={"url": "https://a.example/", "name": "site1"}
        ).status_code
        == 201
    )
    _many(console, {"name": "a", "type": "host"}, source="s1")
    before = list(_sources(console))
    deleted = console.delete("/api/v1/inventory/websites/websites/site1").json()
    assert console.post("/api/v1/inventory/websites/restore", json=deleted).status_code == 200
    assert list(_sources(console)) == before
    batch = console.post(
        "/api/v1/inventory/batch",
        json={
            "items": [{"kind": "website", "source": "websites", "name": "site1"}],
            "action": "delete",
        },
    )
    assert (
        console.post("/api/v1/inventory/batch/undo", json=batch.json()["undo"]).status_code == 200
    )
    assert list(_sources(console)) == before


# F14, F15: zones that do not exist, and zones only nexus.yaml uses.


def test_changing_an_unknown_zone_or_parent_is_refused(console: TestClient) -> None:
    assert (
        console.put(
            "/api/v1/zones", json={"name": "nowhere", "zone": {"name": "fresh"}}
        ).status_code
        == 404
    )
    assert console.post("/api/v1/zones", json={"name": "room"}).status_code == 201
    response = console.put(
        "/api/v1/zones", json={"name": "room", "zone": {"name": "room", "parent": "ghost"}}
    )
    assert response.status_code == 422
    names = {z["name"] for z in console.get("/api/v1/zones").json()}
    assert "fresh" not in names and "ghost" not in names


def test_a_declared_zone_only_nexus_yaml_uses_can_be_deleted(console: TestClient) -> None:
    assert (
        console.post("/api/v1/zones", json={"name": "home", "color": "#5b8def"}).status_code == 201
    )
    deadline = time.monotonic() + 15
    while not any(
        z["name"] == "home" and z["resources"] for z in console.get("/api/v1/zones").json()
    ):
        assert time.monotonic() < deadline
        time.sleep(0.05)
    response = console.delete("/api/v1/zones", params={"name": "home"})
    assert response.status_code == 200, response.text
    assert response.json()["kept"] == ["office"]


# Duplicate items in a bulk action count once.


def test_duplicate_items_count_once(console: TestClient) -> None:
    _many(console, {"name": "a", "type": "host"})
    item = {"kind": "manual", "source": "inventory", "name": "a"}
    result = console.post(
        "/api/v1/inventory/batch", json={"items": [item, item], "action": "delete"}
    ).json()
    assert result["changed"] == 1 and len(result["undo"]["manual"]) == 1


def test_older_exports_with_free_form_vlan_still_import() -> None:
    document = {
        "version": 1,
        "sources": [
            {
                "kind": "manual",
                "name": "lab",
                "resources": [{"name": "sw", "type": "device", "attributes": {"vlan": "mgmt"}}],
            }
        ],
    }
    assert NexusConfig.model_validate(json.loads(json.dumps(document))).sources
