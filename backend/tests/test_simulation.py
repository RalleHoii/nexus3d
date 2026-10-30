from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexus3d.connectors.mock import load_scenario
from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from tests.support import make_settings, sign_in

FAULTS = [f.name for f in load_scenario("demo").faults]


def _open_incidents(client: TestClient) -> list[dict[str, Any]]:
    response = client.get("/api/v1/incidents", params={"state": "open"})
    assert response.status_code == 200
    incidents: list[dict[str, Any]] = response.json()
    return incidents


def _activate(client: TestClient, clock: FixedClock, fault: str) -> dict[str, Any]:
    clock.set(clock.now() + timedelta(seconds=5))  # time passes between start-up and fault
    response = client.put(f"/api/v1/simulation/faults/{fault}")
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    return body


def _resource_id(client: TestClient, external_id: str) -> str:
    items = client.get("/api/v1/resources", params={"limit": 500}).json()["items"]
    return str(next(r["id"] for r in items if r["external_id"] == external_id))


def test_lists_faults(client: TestClient) -> None:
    body = client.get("/api/v1/simulation").json()

    assert body["source"] == "demo"
    assert [f["name"] for f in body["faults"]] == FAULTS
    assert not any(f["active"] for f in body["faults"])


def test_demo_starts_with_one_small_incident(client: TestClient) -> None:
    # The demo's only problem is a degraded backup signal: one small incident.
    titles = [i["title"] for i in _open_incidents(client)]
    assert titles == ["backup degraded"]


@pytest.mark.parametrize("fault", FAULTS)
def test_fault_opens_incident_with_expected_origin(
    client: TestClient, clock: FixedClock, fault: str
) -> None:
    expected = next(f for f in load_scenario("demo").faults if f.name == fault).expected_origin
    before = {i["id"] for i in _open_incidents(client)}

    body = _activate(client, clock, fault)

    assert next(f for f in body["faults"] if f["name"] == fault)["active"] is True
    new = [i for i in _open_incidents(client) if i["id"] not in before]
    assert len(new) == 1, [i["title"] for i in new]
    assert new[0]["simulated"] is True
    assert new[0]["suspected_origin_id"] == _resource_id(client, expected)


def test_stopping_a_fault_resolves_its_incident(client: TestClient, clock: FixedClock) -> None:
    _activate(client, clock, "database-outage")
    [incident] = [i for i in _open_incidents(client) if i["title"].startswith("postgres")]

    client.delete("/api/v1/simulation/faults/database-outage")

    detail = client.get(f"/api/v1/incidents/{incident['id']}").json()
    assert detail["state"] == "resolved"
    assert detail["impacted_ids"] == []
    # Its own events open and close it; the members' status changes (since
    # 2026-10-30) stand between them in time, the one that opened it first.
    own = [e["kind"] for e in detail["events"] if e["kind"].startswith("incident_")]
    assert own[0] == "incident_opened"
    assert own[-1] == "incident_resolved"
    times = [e["at"] for e in detail["events"]]
    assert times == sorted(times)
    assert any(e["kind"] == "status_changed" for e in detail["events"])


def test_timeline_records_simulation_and_status_changes(
    client: TestClient, clock: FixedClock
) -> None:
    _activate(client, clock, "certificate-expired")

    events = client.get("/api/v1/events").json()["items"]

    # Newest first: everything up to and including simulation_started is simulated.
    started = next(i for i, e in enumerate(events) if e["kind"] == "simulation_started")
    during = events[: started + 1]
    assert all(e["simulated"] for e in during)
    changed = {e["resource_name"] for e in during if e["kind"] == "status_changed"}
    assert changed == {"shop.example", "shop.example certificate"}


def test_clear_stops_all_faults(client: TestClient, clock: FixedClock) -> None:
    _activate(client, clock, "database-outage")
    _activate(client, clock, "proxy-misrouting")

    body = client.delete("/api/v1/simulation/faults").json()

    assert not any(f["active"] for f in body["faults"])
    assert [i["title"] for i in _open_incidents(client)] == ["backup degraded"]


def test_unknown_fault_is_404(client: TestClient) -> None:
    response = client.put("/api/v1/simulation/faults/meteor-strike")

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"


def test_simulation_can_be_disabled(database_url: str, clock: FixedClock) -> None:
    settings = make_settings(database_url, simulation=False)
    with TestClient(create_app(settings, clock)) as client:
        sign_in(client)
        assert client.get("/api/v1/simulation").status_code == 404
        assert client.put("/api/v1/simulation/faults/database-outage").status_code == 404


def test_earlier_failure_is_not_absorbed_by_a_later_one(
    client: TestClient, clock: FixedClock
) -> None:
    # backup was degraded before the database failed, so it stays its own incident.
    _activate(client, clock, "database-outage")

    incidents = sorted(_open_incidents(client), key=lambda i: str(i["title"]))

    assert incidents[0]["title"] == "backup down"  # its own incident, now worse (pg_dump fails)
    assert incidents[1]["title"].startswith("postgres down")
    # backup fails itself, so it is not listed as merely "impacted" by the database.
    detail = client.get(f"/api/v1/incidents/{incidents[1]['id']}").json()
    assert _resource_id(client, "backup") not in detail["impacted_ids"]
    assert _resource_id(client, "caddy") in detail["impacted_ids"]


def test_simulation_never_marks_the_real_incident_it_touches(
    client: TestClient, clock: FixedClock
) -> None:
    [real] = _open_incidents(client)
    assert real["simulated"] is False

    _activate(client, clock, "database-outage")
    clock.set(clock.now() + timedelta(seconds=5))
    client.delete("/api/v1/simulation/faults")

    backup = next(i for i in _open_incidents(client) if i["id"] == real["id"])
    # Simulated data touched it, but backup really fails: it stays real (threat model
    # T29, ADR 0028); the events of the simulation stay flagged.
    assert backup["simulated"] is False
    assert backup["severity"] == "degraded"  # recovered from the simulated "down"
    events = client.get("/api/v1/events").json()["items"]
    stopped = next(i for i, e in enumerate(events) if e["kind"] == "simulation_stopped")
    # Everything that undoes the simulation is flagged as well.
    assert all(e["simulated"] for e in events[: stopped + 1])


def test_too_many_event_streams_are_refused(client: TestClient) -> None:
    client.app.state.context.broadcaster.max_subscribers = 0  # type: ignore[attr-defined]

    response = client.get("/api/v1/events/stream")

    assert response.status_code == 503
