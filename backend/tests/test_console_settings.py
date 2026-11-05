"""Console settings and the setup assistant (ADR 0015)."""

import json
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexus3d.auth.service import SetupToken
from nexus3d.db import create_db_engine, create_session_factory, run_migrations, transaction
from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from nexus3d.preferences import store
from nexus3d.preferences.models import SettingRow
from nexus3d.settings import Settings
from tests.support import ADMIN, SETUP_TOKEN, make_settings, sign_in

FAKE_KEY = "fake-provider-key-for-tests-0123456789"


def _unpinned(database_url: str, **overrides: object) -> Settings:
    """Settings that leave demo, assistant and proxy to the console."""
    values: dict[str, object] = {
        "database_url": database_url,
        "sync_interval_seconds": 3600,
        "setup_token": SETUP_TOKEN,
        "egress_loopback": True,  # test sites listen on 127.0.0.1 (see tests/support.py)
    }
    return Settings.model_validate(values | overrides)


@pytest.fixture
def console(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    with TestClient(create_app(_unpinned(database_url), clock)) as client:
        sign_in(client)
        yield client


def _sources(client: TestClient) -> dict[str, dict[str, Any]]:
    return {s["name"]: s for s in client.get("/api/v1/sources").json()}


def _wait_for_sync(client: TestClient, name: str) -> dict[str, Any]:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        source = _sources(client).get(name)
        if source and (source["last_sync_at"] or source["last_sync_error"]):
            return source
        time.sleep(0.05)
    raise AssertionError(f"source {name} was never synced")


def _audit_details(client: TestClient) -> list[str]:
    items = client.get("/api/v1/audit").json()["items"]
    return [i["detail"] or "" for i in items if i["action"] == "settings_changed"]


WEBSITES = {
    "kind": "probe",
    "name": "websites",
    "endpoints": [{"name": "closed", "url": "http://127.0.0.1:9/"}],
}


# --- First account ---


def test_the_first_visitor_may_set_up_while_the_window_is_open() -> None:
    now = [0.0]
    token = SetupToken(window_seconds=900, monotonic=lambda: now[0])

    assert token.open_seconds() == 900
    assert token.consume(None)
    assert not token.consume(None)  # once only


def test_after_the_window_only_the_token_works() -> None:
    now = [0.0]
    token = SetupToken(window_seconds=900, monotonic=lambda: now[0])
    value = token.value
    now[0] = 901

    assert token.open_seconds() == 0
    assert not token.consume(None)
    assert value is not None and token.consume(value)


def test_a_preset_token_closes_the_window() -> None:
    token = SetupToken("operator-chosen-token-123")

    assert token.open_seconds() == 0
    assert not token.consume(None)


def test_setup_without_a_token_in_the_open_window(database_url: str, clock: FixedClock) -> None:
    settings = _unpinned(database_url, setup_token=None)
    with TestClient(create_app(settings, clock)) as client:
        session = client.get("/api/v1/auth/session").json()
        assert session["setup_token_required"] is False
        assert 0 < session["setup_open_seconds"] <= 900

        body = {"username": ADMIN[0], "password": ADMIN[1]}
        response = client.post("/api/v1/auth/setup", json=body)
        assert response.status_code == 200
        client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
        assert (
            client.post("/api/v1/auth/setup", json=body | {"username": "late"}).status_code == 403
        )

        items = client.get("/api/v1/audit").json()["items"]
        [entry] = [e for e in items if e["action"] == "setup_completed"]
        assert entry["detail"].endswith("in the open setup window")


def test_a_preset_token_is_required(anon_client: TestClient) -> None:
    session = anon_client.get("/api/v1/auth/session").json()
    assert session["setup_token_required"] is True
    assert session["setup_open_seconds"] == 0

    body = {"username": ADMIN[0], "password": ADMIN[1]}
    assert anon_client.post("/api/v1/auth/setup", json=body).status_code == 403


def test_the_cookie_is_secure_behind_a_tls_proxy(anon_client: TestClient) -> None:
    body = {"token": SETUP_TOKEN, "username": ADMIN[0], "password": ADMIN[1]}
    response = anon_client.post(
        "/api/v1/auth/setup", json=body, headers={"X-Forwarded-Proto": "https"}
    )

    assert "secure" in response.headers["set-cookie"].lower()


# --- Settings ---


def test_settings_need_a_session(anon_client: TestClient) -> None:
    assert anon_client.get("/api/v1/settings").status_code == 401
    assert anon_client.put("/api/v1/settings/demo", json={"enabled": False}).status_code == 401


def test_fresh_settings(console: TestClient) -> None:
    view = console.get("/api/v1/settings").json()

    assert view["demo"] == {"enabled": True, "pinned": False}
    assert view["sources"] == [] and view["file_sources"] == []
    assert view["assistant"]["provider"] == "none" and not view["assistant"]["active"]
    assert view["proxy"] == {"behind_proxy": False, "pinned": False, "detected": False}
    assert view["onboarding_done"] is False


def test_the_demo_can_be_switched_off_and_on(console: TestClient) -> None:
    assert console.put("/api/v1/settings/demo", json={"enabled": False}).json()["demo"] == {
        "enabled": False,
        "pinned": False,
    }
    assert "demo" not in _sources(console)
    assert console.get("/api/v1/simulation").status_code == 404
    assert console.get("/api/v1/topology").json()["resources"] == []

    console.put("/api/v1/settings/demo", json={"enabled": True})
    assert "demo" in _sources(console)
    assert _audit_details(console)[:2] == ["demo on", "demo off"]


def test_a_demo_set_by_the_operator_cannot_be_changed(client: TestClient) -> None:
    response = client.put("/api/v1/settings/demo", json={"enabled": False})

    assert response.status_code == 409
    assert client.get("/api/v1/settings").json()["demo"] == {"enabled": True, "pinned": True}


def test_added_sources_are_checked_right_away(console: TestClient) -> None:
    view = console.put("/api/v1/settings/sources", json={"sources": [WEBSITES]}).json()

    assert [s["name"] for s in view["sources"]] == ["websites"]
    source = _wait_for_sync(console, "websites")
    assert source["kind"] == "probe" and source["last_sync_error"] is None
    resources = console.get("/api/v1/resources", params={"limit": 500}).json()["items"]
    assert "site:closed" in {r["external_id"] for r in resources}
    assert _audit_details(console)[0] == "sources: websites (websites: 1)"

    console.put("/api/v1/settings/sources", json={"sources": []})
    assert "websites" not in _sources(console)


def test_unchanged_sources_keep_their_state(console: TestClient) -> None:
    fault = console.get("/api/v1/simulation").json()["faults"][0]["name"]
    console.put(f"/api/v1/simulation/faults/{fault}")

    console.put("/api/v1/settings/sources", json={"sources": [WEBSITES]})

    faults = console.get("/api/v1/simulation").json()["faults"]
    assert next(f for f in faults if f["name"] == fault)["active"] is True


@pytest.mark.parametrize(
    ("source", "reason"),
    [
        ({**WEBSITES, "name": "demo"}, "in use"),
        (
            {**WEBSITES, "endpoints": [{"name": "a", "url": "https://user:pw@x.example/"}]},
            "credentials",
        ),
        ({"kind": "docker", "name": "host", "url": "unix:///var/run/docker.sock"}, "proxy"),
        ({**WEBSITES, "command": "rm -rf /"}, "Extra inputs"),
    ],
)
def test_invalid_sources_are_refused(console: TestClient, source: object, reason: str) -> None:
    response = console.put("/api/v1/settings/sources", json={"sources": [source]})

    assert response.status_code == 422
    assert reason in response.text
    assert console.get("/api/v1/settings").json()["sources"] == []


def test_sources_from_the_file_are_shown_and_their_names_reserved(
    database_url: str, clock: FixedClock, tmp_path: Path
) -> None:
    config = tmp_path / "nexus.yaml"
    config.write_text(
        "sources: [{name: websites, kind: probe, endpoints: [{name: a, url: 'http://127.0.0.1:9/'}]}]"
    )
    with TestClient(create_app(_unpinned(database_url, config=config), clock)) as client:
        sign_in(client)
        view = client.get("/api/v1/settings").json()
        assert [s["name"] for s in view["file_sources"]] == ["websites"]

        response = client.put("/api/v1/settings/sources", json={"sources": [WEBSITES]})
        assert response.status_code == 422


def test_the_api_key_is_stored_but_never_returned(console: TestClient) -> None:
    body = {"provider": "anthropic", "api_key": FAKE_KEY}
    response = console.put("/api/v1/settings/assistant", json=body)

    assert response.status_code == 200
    assistant = response.json()["assistant"]
    assert assistant["provider"] == "anthropic"
    assert assistant["api_key_set"] is True and assistant["active"] is True
    assert console.get("/api/v1/diagnoses/assistant").json()["provider"] == "anthropic"
    for path in ("/api/v1/settings", "/api/v1/audit", "/api/v1/diagnoses/assistant"):
        assert FAKE_KEY not in console.get(path).text
    assert _audit_details(console)[0] == "assistant: anthropic, new key"

    # Changing the model keeps the stored key.
    body = {"provider": "anthropic", "model": "another-model"}
    assert console.put("/api/v1/settings/assistant", json=body).json()["assistant"]["api_key_set"]

    removal = {"provider": "none", "remove_api_key": True}
    assistant = console.put("/api/v1/settings/assistant", json=removal).json()["assistant"]
    assert assistant["api_key_set"] is False and assistant["active"] is False


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ({"provider": "anthropic"}, "API key"),
        ({"provider": "openai-compatible", "base_url": "http://127.0.0.1:11434/v1"}, "model"),
        (
            {"provider": "openai-compatible", "base_url": "ftp://x.example", "model": "m"},
            "http(s)",
        ),
    ],
)
def test_incomplete_assistant_settings_are_refused(
    console: TestClient, body: dict[str, str], reason: str
) -> None:
    response = console.put("/api/v1/settings/assistant", json=body)

    assert response.status_code == 422
    assert reason in response.text


def test_an_assistant_set_by_the_operator_cannot_be_changed(
    database_url: str, clock: FixedClock
) -> None:
    settings = _unpinned(database_url, llm_provider="none")
    with TestClient(create_app(settings, clock)) as client:
        sign_in(client)
        body = {"provider": "anthropic", "api_key": FAKE_KEY}
        assert client.put("/api/v1/settings/assistant", json=body).status_code == 409
        assert client.get("/api/v1/settings").json()["assistant"]["pinned"] is True


def _failed_login_detail(client: TestClient) -> str:
    client.post(
        "/api/v1/auth/login",
        json={"username": ADMIN[0], "password": "wrong-password-123"},
        headers={"X-Forwarded-For": "198.51.100.7"},
    )
    items = client.get("/api/v1/audit").json()["items"]
    detail: str = next(i["detail"] for i in items if i["outcome"] == "denied")
    return detail


def test_forwarded_addresses_are_trusted_only_when_switched_on(
    database_url: str, clock: FixedClock
) -> None:
    app = create_app(_unpinned(database_url), clock)
    with TestClient(app, client=("10.0.0.2", 40000)) as client:
        sign_in(client)
        assert _failed_login_detail(client) == "from 10.0.0.2"
        assert client.get("/api/v1/settings", headers={"X-Forwarded-For": "x"}).json()["proxy"][
            "detected"
        ]

        client.put("/api/v1/settings/proxy", json={"behind_proxy": True})
        assert _failed_login_detail(client) == "from 198.51.100.7"

    # A client on a public address cannot claim another one.
    with TestClient(app, client=("203.0.113.5", 40000)) as client:
        sign_in(client)
        assert _failed_login_detail(client) == "from 203.0.113.5"


def test_proxy_trust_set_by_the_operator_is_pinned(database_url: str, clock: FixedClock) -> None:
    settings = make_settings(database_url, forwarded_allow_ips="127.0.0.1")
    with TestClient(create_app(settings, clock)) as client:
        sign_in(client)
        assert client.get("/api/v1/settings").json()["proxy"]["pinned"] is True
        assert client.put("/api/v1/settings/proxy", json={"behind_proxy": False}).status_code == 409


def test_onboarding_is_remembered(console: TestClient) -> None:
    assert console.put("/api/v1/settings/onboarding", json={"done": True}).json()["onboarding_done"]
    assert console.get("/api/v1/settings").json()["onboarding_done"] is True


# --- Review findings ---


def test_a_stored_key_never_follows_another_provider_or_address(console: TestClient) -> None:
    console.put("/api/v1/settings/assistant", json={"provider": "anthropic", "api_key": FAKE_KEY})

    body = {"provider": "openai-compatible", "base_url": "http://192.0.2.10/v1", "model": "m"}
    assistant = console.put("/api/v1/settings/assistant", json=body).json()["assistant"]

    assert assistant["api_key_set"] is False and assistant["active"] is True
    provider = console.app.state.context.diagnosis.assistant  # type: ignore[attr-defined]
    # No Authorization header to the new address (the provider sits behind the AI gate).
    assert provider.inner._headers == {}
    assert _audit_details(console)[0] == "assistant: openai-compatible m, key removed"

    # Back to Anthropic: the key has to be entered again.
    response = console.put("/api/v1/settings/assistant", json={"provider": "anthropic"})
    assert response.status_code == 422
    assert "Anthropic needs an API key" in response.text


def test_a_key_for_one_local_server_is_not_sent_to_another(console: TestClient) -> None:
    first = {"provider": "openai-compatible", "base_url": "http://192.0.2.10/v1", "model": "m"}
    console.put("/api/v1/settings/assistant", json=first | {"api_key": FAKE_KEY})

    moved = first | {"base_url": "http://198.51.100.20/v1"}
    assert not console.put("/api/v1/settings/assistant", json=moved).json()["assistant"][
        "api_key_set"
    ]

    console.put("/api/v1/settings/assistant", json=first | {"api_key": FAKE_KEY})
    kept = console.put("/api/v1/settings/assistant", json=first | {"model": "other"})
    assert kept.json()["assistant"]["api_key_set"] is True


def test_invalid_stored_settings_do_not_stop_the_start(
    database_url: str, clock: FixedClock
) -> None:
    engine = create_db_engine(database_url)
    run_migrations(engine)
    broken = {
        "demo": False,
        "removed_field": 1,
        "sources": [WEBSITES, {"kind": "docker", "name": "x", "url": "unix:///sock"}],
    }
    with transaction(create_session_factory(engine)) as session:
        session.add(
            SettingRow(key="preferences", value=json.dumps(broken), updated_at=datetime.now(UTC))
        )
    engine.dispose()

    with TestClient(create_app(_unpinned(database_url), clock)) as client:
        sign_in(client)
        view = client.get("/api/v1/settings").json()

    assert view["demo"]["enabled"] is False
    assert [s["name"] for s in view["sources"]] == ["websites"]


def test_simultaneous_changes_do_not_undo_each_other(console: TestClient) -> None:
    for attempt in range(5):
        value = attempt % 2 == 0
        with ThreadPoolExecutor(2) as pool:
            done = pool.submit(console.put, "/api/v1/settings/onboarding", json={"done": value})
            proxy = pool.submit(console.put, "/api/v1/settings/proxy", json={"behind_proxy": value})
        assert done.result().status_code == proxy.result().status_code == 200
        view = console.get("/api/v1/settings").json()
        assert (view["onboarding_done"], view["proxy"]["behind_proxy"]) == (value, value)


def test_a_removed_connector_stays_open_for_running_investigations(console: TestClient) -> None:
    console.put("/api/v1/settings/sources", json={"sources": [WEBSITES]})
    _wait_for_sync(console, "websites")
    wiring = console.app.state.wiring  # type: ignore[attr-defined]
    connector = wiring._built["websites"][1].connector

    console.put("/api/v1/settings/sources", json={"sources": []})

    assert not connector._client.is_closed
    assert connector in [s.connector for s in wiring._draining]


def test_console_sources_shadowed_by_the_file_are_reported(
    database_url: str, clock: FixedClock, tmp_path: Path
) -> None:
    engine = create_db_engine(database_url)
    run_migrations(engine)
    with transaction(create_session_factory(engine)) as session:
        store.save(
            session,
            store.Preferences.model_validate({"sources": [WEBSITES]}),
            datetime.now(UTC),
        )
    engine.dispose()
    config = tmp_path / "nexus.yaml"
    config.write_text(
        "sources: [{name: websites, kind: probe, endpoints: [{name: b, url: 'http://127.0.0.1:9/'}]}]"
    )

    with TestClient(create_app(_unpinned(database_url, config=config), clock)) as client:
        sign_in(client)
        view = client.get("/api/v1/settings").json()

    assert view["sources"] == [] and view["shadowed_sources"] == ["websites"]


def test_a_name_reused_for_another_kind_of_source(console: TestClient) -> None:
    console.put("/api/v1/settings/sources", json={"sources": [{**WEBSITES, "name": "home"}]})
    _wait_for_sync(console, "home")

    docker = {"kind": "docker", "name": "home", "url": "http://127.0.0.1:9"}
    console.put("/api/v1/settings/sources", json={"sources": [docker]})

    deadline = time.monotonic() + 10
    while _sources(console)["home"]["kind"] != "docker" and time.monotonic() < deadline:
        time.sleep(0.05)
    assert _sources(console)["home"]["kind"] == "docker"
    resources = console.get("/api/v1/resources", params={"limit": 500}).json()["items"]
    assert "site:closed" not in {r["external_id"] for r in resources}


def test_unknown_fields_in_settings_are_refused(console: TestClient) -> None:
    response = console.put("/api/v1/settings/demo", json={"enabled": False, "enabeld": True})

    assert response.status_code == 422


def test_a_failed_account_creation_gives_the_claim_back() -> None:
    token = SetupToken(window_seconds=900, monotonic=lambda: 0.0)
    value = token.value
    assert value is not None and token.consume(None)

    token.restore(value)

    assert token.consume(value)
