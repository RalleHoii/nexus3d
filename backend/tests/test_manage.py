"""Changing single resources from the console views (M7c)."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from nexus3d.settings import Settings
from tests.support import SETUP_TOKEN, sign_in


@pytest.fixture
def console(database_url: str, clock: FixedClock, tmp_path: Path) -> Iterator[TestClient]:
    config = tmp_path / "nexus.yaml"
    config.write_text(
        "sources: [{name: office, kind: manual, resources: [{name: printer, type: device}]}]"
    )
    settings = Settings.model_validate(
        {
            "database_url": database_url,
            "sync_interval_seconds": 3600,
            "setup_token": SETUP_TOKEN,
            "config": config,
        }
    )
    with TestClient(create_app(settings, clock)) as client:
        sign_in(client)
        yield client


def _sources(client: TestClient) -> list[dict[str, Any]]:
    sources: list[dict[str, Any]] = client.get("/api/v1/settings").json()["sources"]
    return sources


def _shape(sources: list[dict[str, Any]]) -> list[tuple[str, list[tuple[str, list[str]]]]]:
    return [
        (s["name"], [(r["name"], sorted(r.get("depends_on") or [])) for r in s["resources"]])
        for s in sources
    ]


def _add(client: TestClient, resource: dict[str, Any], source: str | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {"resource": resource} | ({"source": source} if source else {})
    response = client.post("/api/v1/inventory/manual", json=body)
    assert response.status_code == 201, response.text
    result: dict[str, Any] = response.json()
    return result


def test_the_first_resource_creates_the_inventory(console: TestClient) -> None:
    result = _add(console, {"name": "router", "type": "device"})

    assert result["source"] == "inventory"
    assert [s["name"] for s in _sources(console)] == ["inventory"]
    managed = {s["name"]: s["managed_by"] for s in console.get("/api/v1/sources").json()}
    assert managed == {"demo": "server", "office": "file", "inventory": "console"}
    assert _add(console, {"name": "nas", "type": "host"})["source"] == "inventory"
    response = console.post(
        "/api/v1/inventory/manual", json={"resource": {"name": "nas", "type": "vm"}}
    )
    assert response.status_code == 409


def test_renaming_keeps_dependencies_also_from_other_sources(console: TestClient) -> None:
    _add(console, {"name": "router", "type": "device"})
    _add(console, {"name": "nas", "type": "host", "depends_on": ["router"]})
    _add(
        console,
        {"name": "photos", "type": "service", "depends_on": ["inventory/router"]},
        source="lab",
    )

    response = console.put(
        "/api/v1/inventory/manual/inventory/router", json={"name": "gateway", "type": "device"}
    )

    assert response.status_code == 200, response.text
    by_name = {r["name"]: r for s in _sources(console) for r in s["resources"]}
    assert by_name["nas"]["depends_on"] == ["gateway"]
    assert by_name["photos"]["depends_on"] == ["inventory/gateway"]


def test_delete_and_restore_are_exact(console: TestClient) -> None:
    _add(console, {"name": "router", "type": "device"})
    _add(console, {"name": "switch", "type": "device"})
    _add(console, {"name": "nas", "type": "host", "depends_on": ["router", "switch"]})
    _add(
        console,
        {"name": "photos", "type": "service", "depends_on": ["inventory/router"]},
        source="lab",
    )
    before = _sources(console)

    deleted = console.delete("/api/v1/inventory/manual/inventory/router").json()

    assert deleted["index"] == 0
    assert sorted((d["source"], d["name"], d["ref"]) for d in deleted["dependents"]) == [
        ("inventory", "nas", "router"),
        ("lab", "photos", "inventory/router"),
    ]
    after = {r["name"]: r for s in _sources(console) for r in s["resources"]}
    assert "router" not in after and after["nas"]["depends_on"] == ["switch"]

    restored = console.post("/api/v1/inventory/manual/restore", json=deleted)
    assert restored.status_code == 200, restored.text
    again = _sources(console)
    assert _shape(again) == _shape(before)
    assert console.post("/api/v1/inventory/manual/restore", json=deleted).status_code == 409


def test_sources_not_managed_by_the_console_cannot_be_changed(console: TestClient) -> None:
    body = {"name": "printer", "type": "device"}
    assert console.put("/api/v1/inventory/manual/office/printer", json=body).status_code == 404
    assert console.delete("/api/v1/inventory/manual/office/printer").status_code == 404
    assert console.delete("/api/v1/inventory/manual/demo/postgres").status_code == 404
    response = console.post("/api/v1/inventory/manual", json={"source": "office", "resource": body})
    assert response.status_code == 409


def test_websites_are_added_and_removed_one_by_one(console: TestClient) -> None:
    first = console.post("/api/v1/inventory/websites", json={"url": "https://shop.example/health"})
    assert first.status_code == 201, first.text
    assert first.json()["endpoint"]["name"] == "shop.example/health"
    console.post("/api/v1/inventory/websites", json={"url": "https://status.example/"})
    [source] = [s for s in _sources(console) if s["kind"] == "probe"]
    assert source["name"] == "websites" and source["zone"] == "websites"
    assert [e["name"] for e in source["endpoints"]] == ["shop.example/health", "status.example"]

    console.delete("/api/v1/inventory/websites/websites/status.example")
    last = console.delete("/api/v1/inventory/websites/websites/shop.example/health").json()

    assert [s for s in _sources(console) if s["kind"] == "probe"] == []  # the last takes the source
    console.post("/api/v1/inventory/websites/restore", json=last)
    [back] = [s for s in _sources(console) if s["kind"] == "probe"]
    assert back["zone"] == "websites" and [e["name"] for e in back["endpoints"]] == [
        "shop.example/health"
    ]


def test_invalid_resources_are_refused_with_the_reason(console: TestClient) -> None:
    bad = {"name": "a", "type": "host", "depends_on": ["nowhere"]}
    response = console.post("/api/v1/inventory/manual", json={"resource": bad})

    assert response.status_code == 422
    assert "unknown resource" in response.text
    assert _sources(console) == []


def test_every_change_is_audited(console: TestClient) -> None:
    _add(console, {"name": "router", "type": "device"})
    console.put(
        "/api/v1/inventory/manual/inventory/router", json={"name": "router", "type": "host"}
    )
    deleted = console.delete("/api/v1/inventory/manual/inventory/router").json()
    console.post("/api/v1/inventory/manual/restore", json=deleted)

    details = [
        i["detail"]
        for i in console.get("/api/v1/audit").json()["items"]
        if i["action"] == "settings_changed"
    ]
    assert details[:4] == [
        "restored inventory/router",
        "deleted inventory/router",
        "changed inventory/router",
        "added inventory/router",
    ]


def test_the_explicit_form_of_a_name_is_renamed_and_removed_too(console: TestClient) -> None:
    _add(console, {"name": "router", "type": "device"})
    _add(console, {"name": "nas", "type": "host", "depends_on": ["inventory/router"]})

    console.put(
        "/api/v1/inventory/manual/inventory/router", json={"name": "gateway", "type": "device"}
    )
    by_name = {r["name"]: r for s in _sources(console) for r in s["resources"]}
    assert by_name["nas"]["depends_on"] == ["inventory/gateway"]

    deleted = console.delete("/api/v1/inventory/manual/inventory/gateway").json()
    assert [d["ref"] for d in deleted["dependents"]] == ["inventory/gateway"]
    console.post("/api/v1/inventory/manual/restore", json=deleted)
    by_name = {r["name"]: r for s in _sources(console) for r in s["resources"]}
    assert by_name["nas"]["depends_on"] == ["inventory/gateway"]
