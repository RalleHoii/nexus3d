from datetime import timedelta
from typing import Any

from fastapi.testclient import TestClient

from nexus3d.domain.clock import FixedClock


def _resources(client: TestClient, **params: Any) -> list[dict[str, Any]]:
    response = client.get("/api/v1/resources", params=params)
    assert response.status_code == 200
    items: list[dict[str, Any]] = response.json()["items"]
    return items


def _by_external(client: TestClient, external_id: str) -> dict[str, Any]:
    return next(r for r in _resources(client, limit=500) if r["external_id"] == external_id)


def test_demo_inventory_is_loaded(client: TestClient) -> None:
    assert len(_resources(client, limit=500)) == 25


def test_sources_report_capabilities(client: TestClient) -> None:
    [source] = client.get("/api/v1/sources").json()

    assert source["name"] == "demo"
    assert source["kind"] == "mock"
    assert "query_logs" not in source["capabilities"]
    assert "sync_resources" in source["capabilities"]
    assert source["last_sync_error"] is None


def test_filter_by_type_and_status(client: TestClient) -> None:
    hosts = _resources(client, type="host")
    degraded = _resources(client, status="degraded")

    assert {r["name"] for r in hosts} == {"edge-vps", "app-vps", "homeserver", "nas"}
    assert [r["external_id"] for r in degraded] == ["backup"]


def test_stale_signal_is_served_as_unknown(client: TestClient) -> None:
    grafana = _by_external(client, "grafana")

    assert grafana["status"] == "unknown"
    assert grafana["stale"] is True

    detail = client.get(f"/api/v1/resources/{grafana['id']}").json()
    [signal] = detail["signals"]
    assert signal["reported_status"] == "healthy"
    assert signal["status"] == "unknown"


def test_everything_goes_stale_when_time_passes_without_sync(
    client: TestClient, clock: FixedClock
) -> None:
    clock.set(clock.now() + timedelta(hours=1))

    statuses = {r["status"] for r in _resources(client, limit=500)}

    assert statuses == {"unknown"}


def test_cursor_pagination_returns_every_resource_once(client: TestClient) -> None:
    seen: list[str] = []
    cursor = None
    while True:
        params: dict[str, Any] = {"limit": 7}
        if cursor:
            params["cursor"] = cursor
        body = client.get("/api/v1/resources", params=params).json()
        seen += [r["id"] for r in body["items"]]
        cursor = body["next_cursor"]
        if cursor is None:
            break

    assert len(seen) == len(set(seen)) == 25


def test_resource_detail_includes_relations(client: TestClient) -> None:
    traefik = _by_external(client, "traefik")
    edge = _by_external(client, "edge-vps")

    detail = client.get(f"/api/v1/resources/{traefik['id']}").json()

    assert {"type": "runs_on", "to_id": edge["id"]}.items() <= next(
        r for r in detail["relations_out"] if r["type"] == "runs_on"
    ).items()
    assert any(r["type"] == "routes_to" for r in detail["relations_in"])


def test_topology_contains_all_resources_and_relations(client: TestClient) -> None:
    body = client.get("/api/v1/topology").json()

    assert len(body["resources"]) == 25
    assert len(body["relations"]) == 44
    assert body["truncated"] is False
    ids = {r["id"] for r in body["resources"]}
    assert all(r["from_id"] in ids and r["to_id"] in ids for r in body["relations"])


def test_unknown_resource_returns_problem_json(client: TestClient) -> None:
    response = client.get("/api/v1/resources/00000000-0000-7000-8000-000000000000")

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json() == {
        "type": "about:blank",
        "title": "Not Found",
        "status": 404,
        "detail": "Resource not found",
    }


def test_invalid_query_returns_problem_json(client: TestClient) -> None:
    response = client.get("/api/v1/resources", params={"cursor": "nope", "limit": 0})

    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert body["title"] == "Unprocessable Content"
    assert {tuple(e["loc"]) for e in body["errors"]} == {("query", "cursor"), ("query", "limit")}
