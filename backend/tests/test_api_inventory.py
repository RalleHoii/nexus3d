from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexus3d.domain.clock import FixedClock
from nexus3d.inventory import queries
from nexus3d.main import create_app
from tests.support import make_settings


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
    assert "query_metrics" not in source["capabilities"]  # declared unsupported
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

    resources = _resources(client, limit=500)

    # Every signal is stale: unknown. A network without any signal has no status at all.
    for r in resources:
        signals = client.get(f"/api/v1/resources/{r['id']}").json()["signals"]
        if r["type"] == "network" and not signals:
            assert r["status"] == "none", r["name"]
        else:
            assert r["status"] == "unknown", r["name"]
    assert {r["status"] for r in resources} == {"unknown", "none"}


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
    assert len(body["relations"]) == 45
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


def test_status_filter_paginates_across_batches(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    unpaged = [r["id"] for r in _resources(client, status="healthy", limit=500)]
    monkeypatch.setattr(queries, "_BATCH_SIZE", 3)

    paged: list[str] = []
    cursor = None
    while True:
        params: dict[str, Any] = {"status": "healthy", "limit": 2}
        if cursor:
            params["cursor"] = cursor
        body = client.get("/api/v1/resources", params=params).json()
        paged += [r["id"] for r in body["items"]]
        cursor = body["next_cursor"]
        if cursor is None:
            break

    assert paged == unpaged


def test_method_not_allowed_keeps_allow_header(client: TestClient) -> None:
    response = client.post("/api/v1/resources")

    assert response.status_code == 405
    assert response.headers["allow"] == "GET"
    assert response.headers["content-type"] == "application/problem+json"


def test_unexpected_error_does_not_leak_details(database_url: str, clock: FixedClock) -> None:
    app = create_app(make_settings(database_url, demo=False), clock)

    @app.get("/boom")
    def boom() -> None:
        raise RuntimeError("secret internal detail")

    with TestClient(app, raise_server_exceptions=False) as test_client:
        response = test_client.get("/boom")

    assert response.status_code == 500
    assert response.json() == {
        "type": "about:blank",
        "title": "Internal Server Error",
        "status": 500,
    }


def test_responses_carry_security_headers(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert "script-src 'self'" in response.headers["content-security-policy"]


def test_the_built_console_is_served_next_to_the_api(
    tmp_path: Path, database_url: str, clock: FixedClock
) -> None:
    (tmp_path / "index.html").write_text("<!doctype html><title>Nexus3d</title>")
    settings = make_settings(database_url, web_dir=tmp_path)
    with TestClient(create_app(settings, clock)) as client:
        page = client.get("/")
        api = client.get("/api/v1/health")
        unknown = client.get("/api/v1/does-not-exist")

    assert page.status_code == 200 and "Nexus3d" in page.text
    assert "script-src 'self'" in page.headers["content-security-policy"]
    assert api.json()["status"] == "ok"
    assert unknown.status_code == 404
    assert unknown.headers["content-type"] == "application/problem+json"


def test_the_entry_points_exist() -> None:
    # `nexus3d` (console script) and `uvicorn nexus3d.main:app` (container, E2E).
    from nexus3d import main

    assert callable(main.run)
    assert main.app.title == "Nexus3d"


def test_empty_environment_variables_count_as_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    from nexus3d.settings import Settings

    for name in ("SETUP_TOKEN", "LLM_API_KEY", "LLM_MODEL", "LLM_BASE_URL", "FORWARDED_ALLOW_IPS"):
        monkeypatch.setenv(f"NEXUS3D_{name}", "")

    settings = Settings()

    assert settings.setup_token is None
    assert settings.llm_api_key is None
    assert settings.forwarded_allow_ips is None
