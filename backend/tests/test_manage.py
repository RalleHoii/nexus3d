"""Changing single resources from the console views (M7c)."""

import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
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


def test_names_with_dot_parts_are_refused_and_site_names_are_normalised(
    console: TestClient,
) -> None:
    """In a URL "." and ".." are resolved by the browser: an edit or delete would reach
    another resource."""
    first = console.post("/api/v1/inventory/websites", json={"url": "https://shop.example/b"})
    second = console.post("/api/v1/inventory/websites", json={"url": "https://shop.example/a/../b"})
    assert first.json()["endpoint"]["name"] == "shop.example/b"
    assert second.json()["endpoint"]["name"] == "shop.example/b-2"  # the same page
    for name in ("..", "a/../b", "./x"):
        response = console.post(
            "/api/v1/inventory/websites", json={"url": "https://x.example/", "name": name}
        )
        assert response.status_code == 422, name
    for name in (".", ".."):
        response = console.post(
            "/api/v1/inventory/manual", json={"resource": {"name": name, "type": "device"}}
        )
        assert response.status_code == 422, name
    # A name with "/" goes as one encoded path segment.
    deleted = console.delete("/api/v1/inventory/websites/websites/shop.example%2Fb-2")
    assert deleted.json()["endpoint"]["name"] == "shop.example/b-2"


def test_a_stale_list_is_refused_instead_of_undoing_changes(console: TestClient) -> None:
    """The settings panel was opened after a delete; Undo restored the resource."""
    _add(console, {"name": "router", "type": "device"})
    deleted = console.delete("/api/v1/inventory/manual/inventory/router").json()
    opened = console.get("/api/v1/settings").json()
    console.post("/api/v1/inventory/manual/restore", json=deleted)

    stale = console.put(
        "/api/v1/settings/sources",
        json={"sources": opened["sources"], "revision": opened["revision"]},
    )

    assert stale.status_code == 409
    assert "changed in the meantime" in stale.text
    assert [s["name"] for s in _sources(console)] == ["inventory"]
    fresh = console.get("/api/v1/settings").json()["revision"]
    ok = console.put("/api/v1/settings/sources", json={"sources": [], "revision": fresh})
    assert ok.status_code == 200


def test_dependencies_on_a_website_follow_its_rename_and_deletion(console: TestClient) -> None:
    console.post("/api/v1/inventory/websites", json={"url": "https://shop.example/"})
    _add(
        console, {"name": "photos", "type": "service", "depends_on": ["websites/site:shop.example"]}
    )

    console.put(
        "/api/v1/inventory/websites/websites/shop.example",
        json={"name": "shop", "url": "https://shop.example/"},
    )
    by_name = {r["name"]: r for s in _sources(console) for r in s.get("resources", [])}
    assert by_name["photos"]["depends_on"] == ["websites/site:shop"]

    deleted = console.delete("/api/v1/inventory/websites/websites/shop").json()
    assert [d["ref"] for d in deleted["dependents"]] == ["websites/site:shop"]
    by_name = {r["name"]: r for s in _sources(console) for r in s.get("resources", [])}
    assert by_name["photos"]["depends_on"] == []
    console.post("/api/v1/inventory/websites/restore", json=deleted)
    by_name = {r["name"]: r for s in _sources(console) for r in s.get("resources", [])}
    assert by_name["photos"]["depends_on"] == ["websites/site:shop"]


def test_a_restore_puts_dependencies_back_in_place_and_adds_nothing_else(
    console: TestClient,
) -> None:
    _add(console, {"name": "router", "type": "device"})
    _add(console, {"name": "switch", "type": "device"})
    _add(console, {"name": "nas", "type": "host", "depends_on": ["router", "switch"]})
    deleted = console.delete("/api/v1/inventory/manual/inventory/router").json()

    forged = {
        **deleted,
        "dependents": [{"source": "inventory", "name": "switch", "ref": "nas", "position": 0}],
    }
    assert console.post("/api/v1/inventory/manual/restore", json=forged).status_code == 422

    console.post("/api/v1/inventory/manual/restore", json=deleted)
    by_name = {r["name"]: r for s in _sources(console) for r in s["resources"]}
    assert by_name["nas"]["depends_on"] == ["router", "switch"]  # the same order


def test_undo_in_any_order_leaves_out_what_is_gone_and_says_so(console: TestClient) -> None:
    _add(console, {"name": "switch", "type": "device"})
    _add(console, {"name": "router", "type": "device", "depends_on": ["switch"]})
    router = console.delete("/api/v1/inventory/manual/inventory/router").json()
    console.delete("/api/v1/inventory/manual/inventory/switch")

    restored = console.post("/api/v1/inventory/manual/restore", json=router)

    assert restored.status_code == 200, restored.text
    assert restored.json()["dropped"] == ["switch"]
    assert restored.json()["resource"]["depends_on"] == []


def test_sources_shadowed_by_the_file_are_left_alone(
    database_url: str, clock: FixedClock, tmp_path: Path
) -> None:
    config = tmp_path / "nexus.yaml"
    settings = Settings.model_validate(
        {
            "database_url": database_url,
            "sync_interval_seconds": 3600,
            "setup_token": SETUP_TOKEN,
            "config": config,
        }
    )
    config.write_text("sources: []")
    with TestClient(create_app(settings, clock)) as client:
        sign_in(client)
        _add(client, {"name": "router", "type": "device"})
        _add(
            client,
            {"name": "old", "type": "device", "depends_on": ["inventory/router"]},
            source="office",
        )
    config.write_text("sources: [{name: office, kind: manual, resources: []}]")
    with TestClient(create_app(settings, clock)) as client:
        sign_in(client)
        deleted = client.delete("/api/v1/inventory/manual/inventory/router").json()
        assert deleted["dependents"] == []  # office is not in effect: not counted, not changed
        stored = client.get("/api/v1/settings").json()
        assert stored["shadowed_sources"] == ["office"]


def test_many_changes_at_once_wait_their_turn_without_using_up_connections(
    console: TestClient,
) -> None:
    """Requests waiting for the settings lock once held a database connection each:
    16 at once used up the pool and stalled the console for 30 s."""

    def add(i: int) -> int:
        return console.post(
            "/api/v1/inventory/manual", json={"resource": {"name": f"d{i}", "type": "device"}}
        ).status_code

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=24) as pool:
        codes = list(pool.map(add, range(24)))

    assert codes == [201] * 24
    assert time.perf_counter() - started < 15
    assert len(_sources(console)[0]["resources"]) == 24
