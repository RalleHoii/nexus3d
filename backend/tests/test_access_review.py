"""Findings of the independent review of stage 2b (roles, zone scope, second factors),
each demonstrated before it was fixed. Numbers follow the review."""

import json
import re
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any

import httpx2 as httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy import select

import nexus3d.api.v1.auth as auth_routes
import nexus3d.api.v1.users as user_routes
from nexus3d.auth import mfa
from nexus3d.auth.models import UserRow
from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from tests.support import ADMIN, SETUP_TOKEN, make_settings, sign_in
from tests.test_access import PASSWORD, _as, _as_admin, _group, _member
from tests.test_mfa import SoftAuthenticator

HIDDEN = [
    "app-vps",
    "shop_default",
    "shop-frontend",
    "shop-api",
    "shop-worker",
    "redis",
    "edge-vps",
    "traefik",
    "status-page",
    "shop.example",
    "status.example",
]


def _names(client: TestClient) -> list[str]:
    return sorted(r["name"] for r in client.get("/api/v1/topology").json()["resources"])


def _mentions(text: str, name: str) -> bool:
    return re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-])", text) is not None


def _otto_of_home(client: TestClient) -> str:
    group = _group(client, "home", ["homeserver"])
    _member(client, "otto", "operator", [group])
    return group


# --- 1, 2: an operator widening its area through zone names ---


def test_1_an_existing_zone_cannot_be_declared_inside_ones_own(client: TestClient) -> None:
    _otto_of_home(client)
    _as(client, "otto")
    before = _names(client)
    added = client.post("/api/v1/zones", json={"name": "app-vps", "parent": "homeserver"})
    assert added.status_code == 409
    declared = client.put(
        "/api/v1/zones",
        json={"name": "app-vps", "zone": {"name": "app-vps", "parent": "homeserver"}},
    )
    assert declared.status_code == 403
    assert _names(client) == before
    # A new name inside the area is still fine.
    assert (
        client.post("/api/v1/zones", json={"name": "rack", "parent": "homeserver"}).status_code
        == 201
    )


def test_2_a_zone_cannot_be_renamed_onto_a_zone_in_use(client: TestClient) -> None:
    _otto_of_home(client)
    _as(client, "otto")
    before = _names(client)
    renamed = client.put("/api/v1/zones", json={"name": "homeserver", "zone": {"name": "edge-vps"}})
    assert renamed.status_code == 409
    assert _names(client) == before
    _as_admin(client)
    assert [g["zones"] for g in client.get("/api/v1/groups").json()] == [["homeserver"]]


# --- 3: the live stream after the account is disabled ---


def test_3_the_stream_ends_when_the_account_is_disabled(database_url: str) -> None:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    app = create_app(make_settings(database_url))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    base = f"http://127.0.0.1:{port}"
    try:
        admin = httpx.Client(base_url=base)
        setup = {"token": SETUP_TOKEN, "username": ADMIN[0], "password": ADMIN[1]}
        admin.headers["X-CSRF-Token"] = admin.post("/api/v1/auth/setup", json=setup).json()[
            "csrf_token"
        ]
        everything = admin.post(
            "/api/v1/groups", json={"name": "all", "all_zones": True, "zones": []}
        ).json()["id"]
        token = admin.post(
            "/api/v1/invitations", json={"role": "viewer", "group_ids": [everything]}
        ).json()["token"]
        vera = httpx.Client(base_url=base)
        accept = {"token": token, "username": "vera", "password": PASSWORD}
        assert vera.post("/api/v1/auth/invitation/accept", json=accept).status_code == 200
        vera_id = next(
            u["id"] for u in admin.get("/api/v1/users").json() if u["username"] == "vera"
        )
        received: list[str] = []
        ended = threading.Event()

        def read() -> None:
            with vera.stream("GET", "/api/v1/events/stream", timeout=None) as response:
                for line in response.iter_lines():
                    if line.startswith("data:"):
                        received.append(json.loads(line[5:])["event"]["kind"])
            ended.set()

        threading.Thread(target=read, daemon=True).start()
        time.sleep(0.5)
        assert admin.put(f"/api/v1/users/{vera_id}", json={"disabled": True}).status_code == 200
        assert admin.put("/api/v1/simulation/faults/database-outage").status_code == 200
        assert ended.wait(5), "the stream stayed open"
        assert received == []
    finally:
        server.should_exit = True
        thread.join(5)


# --- 4, 13: investigations and incident titles of a scoped operator ---


def test_4_an_incident_investigation_names_nothing_outside_the_area(client: TestClient) -> None:
    _otto_of_home(client)
    resource = {
        "name": "secret-billing",
        "type": "service",
        "zone": "app-vps",
        "depends_on": ["demo/postgres"],
    }
    client.post("/api/v1/inventory/manual", json={"source": "lab", "resource": resource})
    assert client.put("/api/v1/simulation/faults/database-outage").status_code == 200
    incident = next(
        i for i in client.get("/api/v1/incidents").json() if i["title"].startswith("postgres")
    )
    total = incident["title"]
    _as(client, "otto")
    detail = client.get(f"/api/v1/incidents/{incident['id']}").json()
    visible = len(detail["members"])
    # 13: the title counts only what otto sees.
    assert detail["title"] == f"postgres down · {visible - 1} affected" != total
    assert all(e["detail"] == detail["title"] for e in detail["events"] if e["incident_id"])
    started = client.post(
        "/api/v1/diagnoses",
        json={"target_kind": "incident", "target_id": incident["id"], "use_assistant": False},
    )
    run_id = started.json()["id"]
    deadline = time.monotonic() + 30
    run: dict[str, Any] = {}
    while time.monotonic() < deadline:
        run = client.get(f"/api/v1/diagnoses/{run_id}").json()
        if run["state"] not in ("queued", "running"):
            break
        time.sleep(0.05)
    assert run["state"] == "succeeded", run
    text = json.dumps(run)
    assert [n for n in [*HIDDEN, "secret-billing"] if _mentions(text, n)] == []
    assert all(c["outcome"] == "success" for c in run["report"]["checks"])


# --- 5: references in the console settings ---


def test_5_settings_show_no_hidden_reference_and_edits_keep_them(client: TestClient) -> None:
    _otto_of_home(client)
    ups = {
        "name": "ups",
        "type": "device",
        "zone": "homeserver",
        "depends_on": ["demo/redis", "demo/postgres"],
        "runs_on": "demo/app-vps",
    }
    assert (
        client.post("/api/v1/inventory/manual", json={"source": "lab", "resource": ups}).status_code
        == 201
    )
    _as(client, "otto")
    text = client.get("/api/v1/settings").text
    assert "redis" not in text and "app-vps" not in text
    seen = client.get("/api/v1/settings").json()["sources"][0]["resources"][0]
    assert seen["depends_on"] == ["demo/postgres"] and seen["runs_on"] is None
    # Saving what otto saw, with a new tag, keeps what otto never saw.
    edited = {**seen, "tags": ["ups"]}
    assert client.put("/api/v1/inventory/manual/lab/ups", json=edited).status_code == 200
    _as_admin(client)
    stored = next(
        r
        for s in client.get("/api/v1/settings").json()["sources"]
        if s["name"] == "lab"
        for r in s["resources"]
    )
    assert stored["depends_on"] == ["demo/postgres", "demo/redis"]
    assert stored["runs_on"] == "demo/app-vps" and stored["tags"] == ["ups"]


# --- 6, 7: nested zones and renames ---


def test_6_a_zone_inside_a_hidden_one_stays_there(client: TestClient) -> None:
    assert (
        client.post("/api/v1/zones", json={"name": "rack", "parent": "homeserver"}).status_code
        == 201
    )
    rackers = _group(client, "rackers", ["rack"])
    _member(client, "otto", "operator", [rackers])
    _as(client, "otto")
    shown = client.get("/api/v1/zones").json()
    assert [(z["name"], z["parent"]) for z in shown] == [("rack", None)]
    keep = {"name": "rack", "zone": {"name": "rack", "color": "#ff0000", "parent": "homeserver"}}
    assert client.put("/api/v1/zones", json=keep).status_code == 200
    # What the console sends: the parent it never saw.
    unseen = {"name": "rack", "zone": {"name": "rack", "color": "#00ff00"}}
    assert client.put("/api/v1/zones", json=unseen).status_code == 200
    _as_admin(client)
    rack = next(z for z in client.get("/api/v1/zones").json() if z["name"] == "rack")
    assert rack["parent"] == "homeserver" and rack["color"] == "#00ff00"
    _as(client, "otto")
    elsewhere = {"name": "rack", "zone": {"name": "rack", "parent": "rack-2"}}
    assert client.put("/api/v1/zones", json=elsewhere).status_code in (403, 422)


def test_7_a_rename_keeps_the_old_name_while_resources_carry_it(client: TestClient) -> None:
    home = _group(client, "home", ["homeserver"])
    _member(client, "vera", "viewer", [home])
    _as(client, "vera")
    before = _names(client)
    _as_admin(client)
    renamed = client.put("/api/v1/zones", json={"name": "homeserver", "zone": {"name": "basement"}})
    assert renamed.json()["kept"] == ["demo"]
    _as(client, "vera")
    assert _names(client) == before


# --- 8: passkeys of a domain-wide relying party ---


def test_8_a_domain_wide_passkey_answers_only_for_the_configured_pages(
    database_url: str, clock: FixedClock
) -> None:
    good, evil = "https://nexus.example.org", "https://evil.example.org"
    settings = make_settings(database_url, webauthn_rp_id="example.org", allowed_origins=[good])
    with TestClient(create_app(settings, clock), base_url=good) as c:
        sign_in(c)
        device = SoftAuthenticator()
        options = c.post("/api/v1/account/passkeys/options", headers={"Origin": good}).json()
        credential = device.create(options, origin=good, rp_id="example.org")
        added = c.post(
            "/api/v1/account/passkeys",
            headers={"Origin": good},
            json={"name": "laptop", "credential": credential},
        )
        assert added.status_code == 201, added.text

        def answer(origin: str, host: str) -> int:
            c.cookies.clear()
            c.headers.pop("X-CSRF-Token", None)
            body = c.post("/api/v1/auth/login", json={"username": ADMIN[0], "password": ADMIN[1]})
            c.headers["X-CSRF-Token"] = body.json()["csrf_token"]
            headers = {"Origin": origin, "Host": host}
            options = c.post("/api/v1/auth/mfa/passkey/options", headers=headers).json()
            signed = device.get(options, origin=origin, rp_id="example.org")
            return c.post(
                "/api/v1/auth/mfa/passkey", headers=headers, json={"credential": signed}
            ).status_code

        assert answer(evil, "evil.example.org") == 401
        assert answer(good, "nexus.example.org") == 200


# --- 9, 10, 11: concurrent requests ---


def _pending(client: TestClient) -> tuple[str, str]:
    client.cookies.clear()
    client.headers.pop("X-CSRF-Token", None)
    body = client.post("/api/v1/auth/login", json={"username": ADMIN[0], "password": ADMIN[1]})
    return client.cookies.get("nexus3d_session") or "", body.json()["csrf_token"]


def _finish(client: TestClient, held: tuple[str, str], body: dict[str, str]) -> int:
    headers = {"X-CSRF-Token": held[1], "Cookie": f"nexus3d_session={held[0]}"}
    return client.post("/api/v1/auth/mfa", json=body, headers=headers).status_code


def test_9_a_code_counts_once_also_when_sent_twice_at_once(
    client: TestClient, clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = client.post("/api/v1/account/totp/setup").json()["secret"]
    first = mfa.totp(secret, mfa.time_step(clock.now()))
    codes = client.post("/api/v1/account/totp/enable", json={"code": first}).json()["codes"]
    clock.set(clock.now() + timedelta(seconds=30))
    sessions = [_pending(client), _pending(client)]
    client.cookies.clear()
    code = mfa.totp(secret, mfa.time_step(clock.now()))
    match, barrier = mfa.match_totp, threading.Barrier(2, timeout=5)

    def slow_match(*args: Any) -> int | None:
        step = match(*args)
        barrier.wait()  # both have read the last step before either claims one
        return step

    monkeypatch.setattr(mfa, "match_totp", slow_match)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda s: _finish(client, s, {"code": code}), sessions))
    assert sorted(results) == [200, 401]
    monkeypatch.undo()

    sessions = [_pending(client), _pending(client)]
    client.cookies.clear()
    use, barrier2 = mfa.use_recovery_code, threading.Barrier(2, timeout=5)

    def slow_use(*args: Any) -> bool:
        barrier2.wait()
        return use(*args)

    monkeypatch.setattr(mfa, "use_recovery_code", slow_use)
    with ThreadPoolExecutor(2) as pool:
        results = list(
            pool.map(lambda s: _finish(client, s, {"recovery_code": codes[0]}), sessions)
        )
    assert sorted(results) == [200, 401]


def test_10_an_invitation_is_accepted_once_also_at_once(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = client.post("/api/v1/invitations", json={"role": "admin"}).json()["token"]
    client.cookies.clear()
    client.headers.pop("X-CSRF-Token", None)
    lookup, barrier = auth_routes._open_invitation, threading.Barrier(2, timeout=5)

    def slow(*args: Any) -> Any:
        row = lookup(*args)
        barrier.wait()
        return row

    monkeypatch.setattr(auth_routes, "_open_invitation", slow)

    def accept(name: str) -> int:
        body = {"token": token, "username": name, "password": PASSWORD}
        return client.post("/api/v1/auth/invitation/accept", json=body).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(accept, ["eve1", "eve2"])) == [200, 403]


def test_11_two_admins_cannot_demote_each_other_at_once(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _member(client, "second", "admin", [])
    ids = {u["username"]: u["id"] for u in client.get("/api/v1/users").json()}
    _as_admin(client)
    first = (client.cookies.get("nexus3d_session"), client.headers["X-CSRF-Token"])
    _as(client, "second")
    second = (client.cookies.get("nexus3d_session"), client.headers["X-CSRF-Token"])
    client.cookies.clear()
    count = user_routes._active_admins

    def slow(session: Any) -> int:
        n = count(session)
        time.sleep(0.3)  # the other demotion would run here
        return n

    monkeypatch.setattr(user_routes, "_active_admins", slow)

    def demote(args: tuple[tuple[str | None, str], str]) -> int:
        (cookie, csrf), target = args
        headers = {"X-CSRF-Token": csrf, "Cookie": f"nexus3d_session={cookie}"}
        return client.put(
            f"/api/v1/users/{target}", json={"role": "viewer"}, headers=headers
        ).status_code

    with ThreadPoolExecutor(2) as pool:
        codes = list(pool.map(demote, [(first, ids["second"]), (second, ids[ADMIN[0]])]))
    assert sorted(codes) == [200, 409]
    factory = client.app.state.context.session_factory  # type: ignore[attr-defined]
    with factory() as session:
        roles = [u.role.value for u in session.scalars(select(UserRow))]
    assert roles.count("admin") == 1


# --- 12: invitation tokens in URLs ---


def test_12_an_invitation_is_looked_up_without_the_token_in_the_url(client: TestClient) -> None:
    token = client.post("/api/v1/invitations", json={"role": "viewer"}).json()["token"]
    client.cookies.clear()
    client.headers.pop("X-CSRF-Token", None)
    assert client.get("/api/v1/auth/invitation", params={"token": token}).status_code == 405
    info = client.post("/api/v1/auth/invitation", json={"token": token}).json()
    assert info["valid"] is True and info["role"] == "viewer"


# --- 13: what exists outside the area ---


def test_13_hidden_and_missing_resources_answer_alike(client: TestClient) -> None:
    _otto_of_home(client)
    payroll = {"name": "payroll-db", "type": "database", "zone": "app-vps"}
    client.post("/api/v1/inventory/manual", json={"source": "lab", "resource": payroll})
    mine = {"name": "ups", "type": "device", "zone": "homeserver", "depends_on": ["lab/payroll-db"]}
    client.post("/api/v1/inventory/manual", json={"source": "lab", "resource": mine})
    _as(client, "otto")
    hidden = client.delete("/api/v1/inventory/manual/lab/payroll-db")
    missing = client.delete("/api/v1/inventory/manual/lab/guess-nothing")
    assert (hidden.status_code, hidden.json()["detail"]) == (
        missing.status_code,
        missing.json()["detail"],
    )
    relation = {
        "source": "lab",
        "name": "ups",
        "type": "depends_on",
        "to_source": "lab",
        "to_id": "payroll-db",
    }
    other = {**relation, "to_id": "guess-nothing"}
    existing = client.post("/api/v1/inventory/relations", json=relation)
    unknown = client.post("/api/v1/inventory/relations", json=other)
    assert existing.status_code == unknown.status_code == 403
