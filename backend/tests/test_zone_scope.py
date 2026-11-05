"""A viewer and an operator in a group of one zone, against every route that takes an
id (finding 9 of the test against a real installation, 2026-11-05): what lies in
another zone, or belongs to another account, is not found, and no answer names it."""

import json
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from nexus3d.auth.models import UserRow
from nexus3d.chat.models import ChatRow
from nexus3d.domain.clock import FixedClock
from nexus3d.llm import Turn
from nexus3d.main import create_app
from tests.llm_fakes import USAGE, ScriptedProvider
from tests.support import ADMIN, make_settings, sign_in
from tests.test_access import HIDDEN, _as, _group, _member, _mentions, _wait_run

# The demo: "homeserver" is the group's zone; redis, shop-api and traefik lie elsewhere.
OUTSIDE = ("redis", "shop-api", "traefik")


@pytest.fixture
def client(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    """With an assistant, so the chat routes get as far as asking whose chat it is."""
    body = {"answer": "Fine.", "resources": [], "evidence": [], "follow_ups": []}
    provider = ScriptedProvider(
        lambda _: Turn(text=json.dumps(body), usage=USAGE, model="test-model")
    )
    with TestClient(create_app(make_settings(database_url), clock, assistant=provider)) as c:
        sign_in(c)
        yield c


def _admins_chat(client: TestClient) -> str:
    """A conversation of the administrator, written directly (no AI needed)."""
    context: Any = client.app.state.context  # type: ignore[attr-defined]
    now = datetime.now(UTC)
    with context.session_factory() as session:
        admin = session.scalars(select(UserRow).where(UserRow.username == ADMIN[0])).one()
        chat = ChatRow(user_id=admin.id, created_at=now, updated_at=now, title="redis notes")
        session.add(chat)
        session.commit()
        return str(chat.id)


def _hidden_ids(client: TestClient) -> dict[str, list[str]]:
    """As the administrator: ids of things outside the zone "homeserver"."""
    for fault in ("cache-outage", "mesh-partition"):
        assert client.put(f"/api/v1/simulation/faults/{fault}").status_code == 200
    resources = {r["name"]: r for r in client.get("/api/v1/topology").json()["resources"]}
    outside = [resources[name]["id"] for name in OUTSIDE]
    hidden = {resources[name]["id"] for name in HIDDEN if name in resources}
    incidents = [
        i["id"]
        for i in client.get("/api/v1/incidents?limit=200").json()
        if i["suspected_origin_id"] in hidden
    ]
    assert incidents, "the faults open incidents outside the zone"
    body = {"target_kind": "resource", "target_id": outside[0], "use_assistant": False}
    run = _wait_run(client, client.post("/api/v1/diagnoses", json=body).json()["id"])
    return {
        "resources": outside,
        "incidents": incidents,
        "runs": [run["id"]],
        "chats": [_admins_chat(client)],
    }


def _requests(ids: dict[str, list[str]]) -> list[tuple[str, str, dict[str, Any] | None]]:
    calls: list[tuple[str, str, dict[str, Any] | None]] = []
    for r in ids["resources"]:
        calls += [
            ("GET", f"/api/v1/resources/{r}", None),
            ("GET", f"/api/v1/resources/{r}/history", None),
            ("GET", f"/api/v1/resources/{r}/checks", None),
            ("POST", f"/api/v1/whatif/{r}", None),
            ("POST", f"/api/v1/rehearsal/resource/{r}", {}),
            (
                "POST",
                "/api/v1/diagnoses",
                {"target_kind": "resource", "target_id": r, "use_assistant": False},
            ),
        ]
    for i in ids["incidents"]:
        calls += [
            ("GET", f"/api/v1/incidents/{i}", None),
            (
                "POST",
                "/api/v1/diagnoses",
                {"target_kind": "incident", "target_id": i, "use_assistant": False},
            ),
        ]
    for run in ids["runs"]:
        calls += [
            ("GET", f"/api/v1/diagnoses/{run}", None),
            ("POST", f"/api/v1/diagnoses/{run}/cancel", None),
        ]
    for chat in ids["chats"]:
        calls += [
            ("GET", f"/api/v1/chats/{chat}", None),
            ("POST", f"/api/v1/chats/{chat}/messages", {"question": "and redis?"}),
            ("POST", f"/api/v1/chats/{chat}/stop", None),
            ("GET", f"/api/v1/chats/{chat}/evidence/{uuid.uuid4()}", None),
            ("DELETE", f"/api/v1/chats/{chat}", None),
        ]
    return calls


def test_ids_from_another_zone_or_account_are_not_found(client: TestClient) -> None:
    home = _group(client, "home", ["homeserver"])
    _member(client, "vera", "viewer", [home])
    _member(client, "otto", "operator", [home])
    ids = _hidden_ids(client)
    calls = _requests(ids)

    for username in ("vera", "otto"):
        _as(client, username)
        for method, path, body in calls:
            response = client.request(method, path, json=body)
            assert response.status_code in (403, 404), (username, method, path, response.text)
            leaked = [name for name in HIDDEN if _mentions(response.text, name)]
            assert leaked == [], (username, method, path, response.text)

    # Nothing was changed on their behalf: the administrator's chat and run are there.
    _as(client, *ADMIN)
    assert client.get(f"/api/v1/chats/{ids['chats'][0]}").status_code == 200
    assert client.get(f"/api/v1/diagnoses/{ids['runs'][0]}").json()["state"] != "cancelled"


def test_lists_hold_nothing_of_another_zone(client: TestClient) -> None:
    home = _group(client, "home", ["homeserver"])
    _member(client, "otto", "operator", [home])
    ids = _hidden_ids(client)
    _as(client, "otto")
    for path in (
        "/api/v1/topology",
        "/api/v1/resources?limit=500",
        "/api/v1/relations?limit=500",
        "/api/v1/incidents?limit=200",
        "/api/v1/events?limit=500",
        "/api/v1/diagnoses?limit=100",
        "/api/v1/chats",
        "/api/v1/alerts",
        "/api/v1/audit",
        "/api/v1/zones",
    ):
        response = client.get(path)
        assert response.status_code == 200, (path, response.text)
        hidden = [i for group in ids.values() for i in group if i in response.text]
        assert hidden == [], (path, hidden)
        leaked = [name for name in HIDDEN if _mentions(response.text, name)]
        assert leaked == [], (path, leaked)
