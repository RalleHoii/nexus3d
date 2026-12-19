"""How many resources a source has, for the console to leave empty ones out of its lists
(live test 2026-12-19: a source by hand whose objects were all deleted stayed in the
header)."""

import time
from typing import Any

from fastapi.testclient import TestClient


def _sources(client: TestClient) -> dict[str, dict[str, Any]]:
    return {s["name"]: s for s in client.get("/api/v1/sources").json()}


def _until(client: TestClient, name: str, count: int) -> dict[str, Any]:
    for _ in range(200):  # the sync after a change runs in the background
        found = _sources(client).get(name)
        if found is not None and found["resource_count"] == count:
            return found
        time.sleep(0.05)
    raise AssertionError(f"{name}: {_sources(client).get(name)}")


def test_a_source_tells_how_many_resources_it_has(client: TestClient) -> None:
    assert _sources(client)["demo"]["resource_count"] == 25
    added = client.post(
        "/api/v1/inventory/manual", json={"resource": {"name": "nas", "type": "device"}}
    )
    assert added.status_code == 201, added.text
    source = added.json()["source"]
    _until(client, source, 1)
    assert client.delete(f"/api/v1/inventory/manual/{source}/nas").status_code == 200
    empty = _until(client, source, 0)
    assert empty["last_sync_error"] is None
