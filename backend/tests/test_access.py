"""Roles, groups scoped to zones and accounts (ADR 0020)."""

import json
import re
import time
import uuid
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nexus3d.api.security import CurrentUser
from nexus3d.api.v1.auth import INVITE_LIMIT
from nexus3d.api.v1.incidents import _selector
from nexus3d.auth import service
from nexus3d.domain import Role
from nexus3d.domain.clock import FixedClock
from nexus3d.incidents.views import EventView
from nexus3d.main import create_app
from tests.support import ADMIN, make_settings, sign_in

PASSWORD = "a long and unusual passphrase 42"
ROLE_ONLY = {"Operators and administrators only", "Administrators only"}

# Minimum role of every route; a new route must be added here (the test fails otherwise).
REQUIRED: dict[tuple[str, str], str] = {
    ("GET", "/api/v1/audit"): "viewer",
    ("GET", "/api/v1/diagnoses"): "viewer",
    ("POST", "/api/v1/diagnoses"): "operator",
    ("GET", "/api/v1/diagnoses/assistant"): "viewer",
    ("GET", "/api/v1/diagnoses/{run_id}"): "viewer",
    ("POST", "/api/v1/diagnoses/{run_id}/cancel"): "operator",
    ("GET", "/api/v1/events"): "viewer",
    ("GET", "/api/v1/events/stream"): "viewer",
    ("GET", "/api/v1/incidents"): "viewer",
    ("GET", "/api/v1/incidents/{incident_id}"): "viewer",
    ("POST", "/api/v1/inventory/batch"): "operator",
    ("POST", "/api/v1/inventory/batch/undo"): "operator",
    ("POST", "/api/v1/inventory/manual"): "operator",
    ("POST", "/api/v1/inventory/manual/many"): "operator",
    ("POST", "/api/v1/inventory/manual/restore"): "operator",
    ("PUT", "/api/v1/inventory/manual/{source}/{name}"): "operator",
    ("DELETE", "/api/v1/inventory/manual/{source}/{name}"): "operator",
    ("POST", "/api/v1/inventory/relations"): "operator",
    ("DELETE", "/api/v1/inventory/relations"): "operator",
    ("POST", "/api/v1/inventory/websites"): "operator",
    ("POST", "/api/v1/inventory/websites/restore"): "operator",
    ("PUT", "/api/v1/inventory/websites/{source}/{name}"): "operator",
    ("DELETE", "/api/v1/inventory/websites/{source}/{name}"): "operator",
    ("GET", "/api/v1/relations"): "viewer",
    ("GET", "/api/v1/resources"): "viewer",
    ("GET", "/api/v1/resources/{resource_id}"): "viewer",
    ("GET", "/api/v1/settings"): "viewer",
    ("PUT", "/api/v1/settings/assistant"): "admin",
    ("PUT", "/api/v1/settings/demo"): "admin",
    ("GET", "/api/v1/settings/export"): "admin",
    ("POST", "/api/v1/settings/import"): "admin",
    ("POST", "/api/v1/settings/import/preview"): "admin",
    ("PUT", "/api/v1/settings/onboarding"): "admin",
    ("PUT", "/api/v1/settings/proxy"): "admin",
    ("PUT", "/api/v1/settings/security"): "admin",
    ("PUT", "/api/v1/settings/egress"): "admin",
    ("PUT", "/api/v1/settings/sources"): "admin",
    ("GET", "/api/v1/simulation"): "viewer",
    ("DELETE", "/api/v1/simulation/faults"): "operator",
    ("PUT", "/api/v1/simulation/faults/{name}"): "operator",
    ("DELETE", "/api/v1/simulation/faults/{name}"): "operator",
    ("GET", "/api/v1/sources"): "viewer",
    ("GET", "/api/v1/topology"): "viewer",
    ("GET", "/api/v1/zones"): "viewer",
    ("POST", "/api/v1/zones"): "operator",
    ("PUT", "/api/v1/zones"): "operator",
    ("DELETE", "/api/v1/zones"): "operator",
    ("GET", "/api/v1/users"): "admin",
    ("PUT", "/api/v1/users/{user_id}"): "admin",
    ("DELETE", "/api/v1/users/{user_id}"): "admin",
    ("GET", "/api/v1/users/{user_id}/sessions"): "admin",
    ("DELETE", "/api/v1/users/{user_id}/sessions"): "admin",
    ("DELETE", "/api/v1/users/{user_id}/second-factors"): "admin",
    ("GET", "/api/v1/groups"): "admin",
    ("POST", "/api/v1/groups"): "admin",
    ("PUT", "/api/v1/groups/{group_id}"): "admin",
    ("DELETE", "/api/v1/groups/{group_id}"): "admin",
    ("GET", "/api/v1/invitations"): "admin",
    ("POST", "/api/v1/invitations"): "admin",
    ("DELETE", "/api/v1/invitations/{invitation_id}"): "admin",
    ("GET", "/api/v1/account"): "viewer",
    ("POST", "/api/v1/account/sso/unlink"): "viewer",
    ("PUT", "/api/v1/account/password"): "viewer",
    ("GET", "/api/v1/account/sessions"): "viewer",
    ("DELETE", "/api/v1/account/sessions/{session_id}"): "viewer",
    ("GET", "/api/v1/account/second-factors"): "viewer",
    ("POST", "/api/v1/account/totp/setup"): "viewer",
    ("POST", "/api/v1/account/totp/enable"): "viewer",
    ("POST", "/api/v1/account/totp/disable"): "viewer",
    ("POST", "/api/v1/account/recovery-codes"): "viewer",
    ("POST", "/api/v1/account/passkeys/options"): "viewer",
    ("POST", "/api/v1/account/passkeys"): "viewer",
    ("DELETE", "/api/v1/account/passkeys/{passkey_id}"): "viewer",
    ("GET", "/api/v1/alerts"): "viewer",
    ("POST", "/api/v1/alerts/{alert_id}/acknowledge"): "operator",
    ("GET", "/api/v1/alerts/silences"): "viewer",
    ("POST", "/api/v1/alerts/silences"): "operator",
    ("DELETE", "/api/v1/alerts/silences/{silence_id}"): "operator",
    ("GET", "/api/v1/alerts/channels"): "admin",
    ("POST", "/api/v1/alerts/channels"): "admin",
    ("PUT", "/api/v1/alerts/channels/{channel_id}"): "admin",
    ("DELETE", "/api/v1/alerts/channels/{channel_id}"): "admin",
    ("POST", "/api/v1/alerts/channels/{channel_id}/test"): "admin",
    ("GET", "/api/v1/alerts/rules"): "admin",
    ("POST", "/api/v1/alerts/rules"): "admin",
    ("PUT", "/api/v1/alerts/rules/{rule_id}"): "admin",
    ("DELETE", "/api/v1/alerts/rules/{rule_id}"): "admin",
    ("POST", "/api/v1/proposals"): "operator",
    ("POST", "/api/v1/proposals/{proposal_id}/apply"): "operator",
    ("POST", "/api/v1/proposals/{proposal_id}/undo"): "operator",
    ("GET", "/api/v1/proposals/{proposal_id}"): "operator",
    ("POST", "/api/v1/whatif/{resource_id}"): "viewer",
    ("GET", "/api/v1/load"): "viewer",
    ("GET", "/api/v1/resources/{resource_id}/history"): "viewer",
    ("GET", "/api/v1/resources/{resource_id}/checks"): "viewer",
    ("GET", "/api/v1/rehearsal"): "viewer",
    ("POST", "/api/v1/rehearsal/resource/{resource_id}"): "operator",
    ("POST", "/api/v1/rehearsal/scenarios/{name}"): "operator",
    ("POST", "/api/v1/rehearsal/stop"): "operator",
    ("GET", "/api/v1/scenarios"): "viewer",
    ("PUT", "/api/v1/scenarios"): "operator",
    ("GET", "/api/v1/agents"): "admin",
    ("POST", "/api/v1/agents"): "admin",
    ("GET", "/api/v1/agents/address"): "admin",
    ("PUT", "/api/v1/agents/address"): "admin",
    ("POST", "/api/v1/agents/{name}/token"): "admin",
    ("POST", "/api/v1/agents/{name}/revoke"): "admin",
    ("DELETE", "/api/v1/agents/{name}"): "admin",
    ("PUT", "/api/v1/agents/{name}/discovery"): "admin",
    ("POST", "/api/v1/agents/exclude"): "admin",
    ("GET", "/api/v1/backups"): "admin",
    ("PUT", "/api/v1/backups/settings"): "admin",
    ("POST", "/api/v1/backups"): "admin",
    ("GET", "/api/v1/chats"): "operator",
    ("POST", "/api/v1/chats"): "operator",
    ("GET", "/api/v1/chats/{chat_id}"): "operator",
    ("POST", "/api/v1/chats/{chat_id}/messages"): "operator",
    ("DELETE", "/api/v1/chats/{chat_id}"): "operator",
    ("POST", "/api/v1/chats/{chat_id}/stop"): "operator",
    ("GET", "/api/v1/push"): "viewer",
    ("POST", "/api/v1/push/subscriptions"): "viewer",
    ("POST", "/api/v1/push/unsubscribe"): "viewer",
    ("POST", "/api/v1/push/test"): "viewer",
    ("GET", "/api/v1/updates"): "admin",
    ("PUT", "/api/v1/updates"): "admin",
    ("GET", "/api/v1/chats/{chat_id}/evidence/{evidence_id}"): "operator",
    ("PUT", "/api/v1/settings/ai"): "admin",
    ("PUT", "/api/v1/settings/ai/notes"): "admin",
    ("PUT", "/api/v1/settings/sources/{name}/token"): "admin",
    ("PUT", "/api/v1/settings/appearance"): "admin",
    ("PUT", "/api/v1/account/theme"): "viewer",
    ("POST", "/api/v1/settings/assistant/test"): "admin",
}
OPEN = {
    "/api/v1/health",
    "/api/v1/auth/session",
    "/api/v1/auth/login",
    "/api/v1/auth/logout",
    "/api/v1/appearance",
}
OPEN_PREFIXES = (
    "/api/v1/auth/setup",
    "/api/v1/auth/invitation",
    "/api/v1/auth/mfa",
    "/api/v1/auth/oidc",
)
RANK = {"viewer": 0, "operator": 1, "admin": 2}


@pytest.fixture
def client(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    with TestClient(create_app(make_settings(database_url), clock)) as c:
        sign_in(c)
        yield c


def _as(client: TestClient, username: str, password: str = PASSWORD) -> None:
    """Sign in as someone else on the same client."""
    client.cookies.clear()
    client.headers.pop("X-CSRF-Token", None)
    response = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    client.headers["X-CSRF-Token"] = response.json()["csrf_token"]


def _as_admin(client: TestClient) -> None:
    _as(client, *ADMIN)


def _group(client: TestClient, name: str, zones: list[str] | None) -> str:
    body = {"name": name, "all_zones": zones is None, "zones": zones or []}
    response = client.post("/api/v1/groups", json=body)
    assert response.status_code == 201, response.text
    group_id: str = response.json()["id"]
    return group_id


def _member(client: TestClient, username: str, role: str, groups: list[str]) -> None:
    """Invite and accept: an account with that role and those groups."""
    _as_admin(client)
    response = client.post("/api/v1/invitations", json={"role": role, "group_ids": groups})
    assert response.status_code == 201, response.text
    token = response.json()["token"]
    client.cookies.clear()
    client.headers.pop("X-CSRF-Token", None)
    body = {"token": token, "username": username, "password": PASSWORD}
    accepted = client.post("/api/v1/auth/invitation/accept", json=body)
    assert accepted.status_code == 200, accepted.text
    _as_admin(client)


def _call(client: TestClient, method: str, template: str) -> Any:
    path = re.sub(r"\{[^}]+\}", str(uuid.uuid4()), template)
    if method in ("POST", "PUT"):
        return client.request(method, path, json={})
    if template == "/api/v1/events/stream":
        return None  # streams forever when allowed; covered by the other routes' rule
    return client.request(method, path)


def test_every_route_has_a_minimum_role(client: TestClient) -> None:
    app = client.app
    assert isinstance(app, FastAPI)
    routes = {
        (method.upper(), template)
        for template, operations in app.openapi()["paths"].items()
        for method in operations
        if template not in OPEN and not template.startswith(OPEN_PREFIXES)
    }
    assert routes == set(REQUIRED)


@pytest.mark.parametrize("area", ["all zones", "homeserver"])
def test_permission_matrix(client: TestClient, area: str) -> None:
    """Every role times every route times two areas: below the minimum role 403 with
    the role's reason, from it on never that 403."""
    group = _group(client, "team", None if area == "all zones" else ["homeserver"])
    _member(client, "vera", "viewer", [group])
    _member(client, "otto", "operator", [group])
    for username, role in (("vera", "viewer"), ("otto", "operator"), (ADMIN[0], "admin")):
        _as(client, username, ADMIN[1] if role == "admin" else PASSWORD)
        for (method, template), needed in REQUIRED.items():
            response = _call(client, method, template)
            if response is None:
                continue
            denied = response.status_code == 403 and response.json().get("detail") in ROLE_ONLY
            assert denied == (RANK[role] < RANK[needed]), (role, method, template, response.text)


# --- a viewer of one zone sees nothing of another ---


HIDDEN = [
    "app-vps", "shop_default", "shop-frontend", "shop-api", "shop-worker", "redis",
    "edge-vps", "traefik", "status-page", "shop.example", "status.example", "wg-mesh",
]  # fmt: skip
VISIBLE = ["homeserver", "nas", "caddy", "postgres", "nextcloud", "grafana", "cloud.example"]


def _mentions(text: str, name: str) -> bool:
    return re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-])", text) is not None


def _gather(client: TestClient) -> str:
    """Everything a user reads, as one text."""
    texts: list[str] = []

    def get(path: str) -> Any:
        response = client.get(path)
        texts.append(response.text)
        return response.json() if response.status_code == 200 else None

    for path in (
        "/api/v1/topology",
        "/api/v1/resources?limit=500",
        "/api/v1/relations?limit=500",
        "/api/v1/sources",
        "/api/v1/events?limit=500",
        "/api/v1/zones",
        "/api/v1/settings",
        "/api/v1/audit",
        "/api/v1/simulation",
        "/api/v1/account",
        "/api/v1/diagnoses?limit=100",
    ):
        get(path)
    for r in get("/api/v1/topology")["resources"]:
        get(f"/api/v1/resources/{r['id']}")
    for i in get("/api/v1/incidents?limit=200") or []:
        get(f"/api/v1/incidents/{i['id']}")
    for run in get("/api/v1/diagnoses?limit=100") or []:
        get(f"/api/v1/diagnoses/{run['id']}")
    return "\n".join(texts)


def _wait_run(client: TestClient, run_id: str) -> dict[str, Any]:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        run: dict[str, Any] = client.get(f"/api/v1/diagnoses/{run_id}").json()
        if run["state"] not in ("queued", "running"):
            return run
        time.sleep(0.1)
    raise AssertionError("run did not finish")


def test_a_viewer_of_one_zone_sees_no_name_of_another(client: TestClient) -> None:
    home = _group(client, "home", ["homeserver"])
    _member(client, "vera", "viewer", [home])
    _member(client, "otto", "operator", [home])
    # Failures in and across zones: incidents, events and runs to filter.
    for fault in ("database-outage", "mesh-partition", "cache-outage"):
        assert client.put(f"/api/v1/simulation/faults/{fault}").status_code == 200
    topology = client.get("/api/v1/topology").json()
    ids = {r["name"]: r["id"] for r in topology["resources"]}
    for target in ("shop-api", "postgres"):
        body = {"target_kind": "resource", "target_id": ids[target], "use_assistant": False}
        _wait_run(client, client.post("/api/v1/diagnoses", json=body).json()["id"])
    _as(client, "otto")
    body = {"target_kind": "resource", "target_id": ids["postgres"], "use_assistant": False}
    started = client.post("/api/v1/diagnoses", json=body)
    assert started.status_code == 202, started.text
    run = _wait_run(client, started.json()["id"])
    assert run["evidence"], run
    hidden_target = {"target_kind": "resource", "target_id": ids["shop-api"]}
    assert client.post("/api/v1/diagnoses", json=hidden_target).status_code == 404

    _as(client, "vera")
    text = _gather(client)

    leaked = [name for name in HIDDEN if _mentions(text, name)]
    assert leaked == []
    assert all(_mentions(text, name) for name in VISIBLE)
    assert "outside your area" in text.lower() or "00000000-0000-0000-0000-000000000000" in text
    assert client.get("/api/v1/simulation").status_code == 404
    assert client.get(f"/api/v1/resources/{ids['redis']}").status_code == 404
    runs = client.get("/api/v1/diagnoses?limit=100").json()
    assert [r["requested_by"] for r in runs] == ["otto"]  # the admin's runs saw more


def test_the_live_stream_filters_per_user(client: TestClient) -> None:
    """The selector the stream uses for a scoped user drops events of other zones."""

    assert client.put("/api/v1/simulation/faults/cache-outage").status_code == 200
    assert client.put("/api/v1/simulation/faults/database-outage").status_code == 200
    events = client.get("/api/v1/events?limit=500").json()["items"]
    app = client.app
    assert isinstance(app, FastAPI)
    viewer = CurrentUser(id="x", username="v", role=Role.VIEWER, zones=frozenset({"homeserver"}))
    select = _selector(app.state.context, lambda: viewer)
    shown = [select(EventView.model_validate(e)) for e in events]
    names = {e.resource_name for e in shown if e is not None and e.resource_name}
    assert "postgres" in names and "redis" not in names
    assert all(
        e is None or e.kind not in ("simulation_started", "simulation_stopped") for e in shown
    )


# --- changes by an operator of one zone ---


def test_an_operator_changes_only_its_area(client: TestClient) -> None:
    home = _group(client, "home", ["homeserver"])
    _member(client, "otto", "operator", [home])
    _as(client, "otto")

    def add(resource: dict[str, Any], source: str = "lab") -> int:
        body = {"resource": resource, "source": source}
        return client.post("/api/v1/inventory/manual", json=body).status_code

    assert add({"name": "ups", "type": "device", "zone": "homeserver"}) == 201
    assert add({"name": "x", "type": "device", "zone": "app-vps"}) == 403
    assert add({"name": "y", "type": "device"}) == 403  # no zone: outside every area
    assert (
        add({"name": "z", "type": "device", "zone": "homeserver", "depends_on": ["demo/redis"]})
        == 403
    )
    assert (
        add({"name": "w", "type": "device", "zone": "homeserver", "depends_on": ["demo/postgres"]})
        == 201
    )
    moved = client.put(
        "/api/v1/inventory/manual/lab/ups",
        json={"name": "ups", "type": "device", "zone": "app-vps"},
    )
    assert moved.status_code == 403
    assert (
        client.post("/api/v1/zones", json={"name": "rack", "parent": "homeserver"}).status_code
        == 201
    )
    assert client.post("/api/v1/zones", json={"name": "top"}).status_code == 403
    assert client.post(
        "/api/v1/zones", json={"name": "under-app", "parent": "app-vps"}
    ).status_code in (403, 422)
    assert client.get("/api/v1/settings/export").status_code == 403

    _as_admin(client)
    assert (
        client.post(
            "/api/v1/inventory/manual",
            json={"source": "lab", "resource": {"name": "a1", "type": "host", "zone": "app-vps"}},
        ).status_code
        == 201
    )
    _as(client, "otto")
    assert client.delete("/api/v1/inventory/manual/lab/a1").status_code == 403
    sources = client.get("/api/v1/settings").json()["sources"]
    assert [r["name"] for s in sources for r in s.get("resources", [])] == ["ups", "w"]


def test_renaming_a_zone_keeps_groups_in_step(client: TestClient) -> None:
    group = _group(client, "home", ["homeserver"])
    _member(client, "otto", "operator", [group])
    client.post(
        "/api/v1/inventory/manual",
        json={"source": "lab", "resource": {"name": "ups", "type": "device", "zone": "homeserver"}},
    )
    _as(client, "otto")
    response = client.put(
        "/api/v1/zones", json={"name": "homeserver", "zone": {"name": "basement"}}
    )
    assert response.status_code == 200, response.text
    _as_admin(client)
    groups = {g["name"]: g for g in client.get("/api/v1/groups").json()}
    # The demo keeps "homeserver", so the group keeps it too (and gains the new name).
    assert groups["home"]["zones"] == ["homeserver", "basement"]
    deleted = client.delete("/api/v1/zones", params={"name": "basement", "move_to": "app-vps"})
    assert deleted.status_code == 200, deleted.text
    groups = {g["name"]: g for g in client.get("/api/v1/groups").json()}
    assert groups["home"]["zones"] == ["homeserver"]  # lost basement, did not gain app-vps


# --- accounts ---


def test_an_invitation_works_once_and_not_after_expiry(
    client: TestClient, clock: FixedClock
) -> None:
    token = client.post("/api/v1/invitations", json={"role": "viewer"}).json()["token"]
    client.cookies.clear()
    client.headers.pop("X-CSRF-Token", None)
    info = client.post("/api/v1/auth/invitation", json={"token": token}).json()
    assert info["valid"] and info["role"] == "viewer"
    weak = {"token": token, "username": "vera", "password": "password1234"}
    assert client.post("/api/v1/auth/invitation/accept", json=weak).status_code == 422
    body = {"token": token, "username": "vera", "password": PASSWORD}
    assert client.post("/api/v1/auth/invitation/accept", json=body).status_code == 200
    assert client.get("/api/v1/auth/session").json()["role"] == "viewer"
    client.cookies.clear()
    again = {**body, "username": "vera2"}
    assert client.post("/api/v1/auth/invitation/accept", json=again).status_code == 403

    _as_admin(client)
    late = client.post("/api/v1/invitations", json={"role": "admin"}).json()["token"]
    clock.set(clock.now() + timedelta(hours=73))
    _as_admin(client)
    client.cookies.clear()
    expired = {"token": late, "username": "eve", "password": PASSWORD}
    assert client.post("/api/v1/auth/invitation/accept", json=expired).status_code == 403


def test_invitation_look_ups_are_throttled_per_address(client: TestClient) -> None:
    client.cookies.clear()
    client.headers.pop("X-CSRF-Token", None)
    guess = {"token": "x" * 43}
    for _ in range(INVITE_LIMIT):
        response = client.post("/api/v1/auth/invitation", json=guess)
        assert response.status_code == 200 and response.json() == {
            "valid": False,
            "role": None,
            "expires_at": None,
        }
    blocked = client.post("/api/v1/auth/invitation", json=guess)
    assert blocked.status_code == 429 and "Retry-After" in blocked.headers
    body = {**guess, "username": "eve", "password": PASSWORD}
    assert client.post("/api/v1/auth/invitation/accept", json=body).status_code == 429


def test_disabling_ends_sessions_and_the_last_admin_stays(client: TestClient) -> None:
    _member(client, "vera", "viewer", [])
    users = {u["username"]: u for u in client.get("/api/v1/users").json()}
    me = users[ADMIN[0]]["id"]
    assert client.put(f"/api/v1/users/{me}", json={"role": "viewer"}).status_code == 409
    assert client.put(f"/api/v1/users/{me}", json={"disabled": True}).status_code == 409
    assert client.delete(f"/api/v1/users/{me}").status_code == 409

    _as(client, "vera")
    vera_csrf = client.headers["X-CSRF-Token"]
    vera_cookies = dict(client.cookies)
    _as_admin(client)
    response = client.put(f"/api/v1/users/{users['vera']['id']}", json={"disabled": True})
    assert response.status_code == 200 and response.json()["disabled"]
    client.cookies.clear()
    for k, v in vera_cookies.items():
        client.cookies.set(k, v)
    client.headers["X-CSRF-Token"] = vera_csrf
    assert client.get("/api/v1/topology").status_code == 401
    bad = client.post("/api/v1/auth/login", json={"username": "vera", "password": PASSWORD})
    assert bad.status_code == 401


def test_a_new_password_ends_the_other_sessions(client: TestClient) -> None:
    _member(client, "vera", "viewer", [])
    _as(client, "vera")
    other = dict(client.cookies)
    _as(client, "vera")
    assert len(client.get("/api/v1/account/sessions").json()) >= 2
    wrong = {"current": "not it at all 123", "new": "another long passphrase 7"}
    assert client.put("/api/v1/account/password", json=wrong).status_code == 403
    common = {"current": PASSWORD, "new": "qwerty123456"}
    assert client.put("/api/v1/account/password", json=common).status_code == 422
    good = {"current": PASSWORD, "new": "another long passphrase 7"}
    assert client.put("/api/v1/account/password", json=good).status_code == 204
    sessions = client.get("/api/v1/account/sessions").json()
    assert len(sessions) == 1 and sessions[0]["current"]
    client.cookies.clear()
    for k, v in other.items():
        client.cookies.set(k, v)
    assert client.get("/api/v1/topology").status_code == 401


@pytest.mark.parametrize(
    ("password", "ok"),
    [
        ("short", False),
        ("password1234", False),
        ("aaaaaaaaaaaaaaaa", False),
        ("vera vera vera", False),
        ("Ünïcödé pässwörd ok", True),
        ("correct horse battery", True),
    ],
)
def test_passwords_follow_nist(password: str, ok: bool) -> None:
    assert (service.check_password(password, "vera") is None) == ok


def test_audit_shows_others_only_to_admins(client: TestClient) -> None:
    _member(client, "vera", "viewer", [])
    _as(client, "vera")
    actors = {e["actor"] for e in client.get("/api/v1/audit").json()["items"]}
    assert actors == {"vera"}
    _as_admin(client)
    actors = {e["actor"] for e in client.get("/api/v1/audit").json()["items"]}
    assert {"vera", ADMIN[0]} <= actors
    assert json.dumps(client.get("/api/v1/users").json()).count("vera") == 1
