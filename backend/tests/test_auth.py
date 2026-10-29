import re
import uuid
from concurrent.futures import ThreadPoolExecutor

from fastapi import FastAPI
from fastapi.testclient import TestClient

from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from tests.support import ADMIN, SETUP_TOKEN, make_settings, sign_in


def _audit(client: TestClient) -> list[dict[str, object]]:
    sign_in(client)
    items: list[dict[str, object]] = client.get("/api/v1/audit").json()["items"]
    return items


PUBLIC = {
    "/api/v1/health",
    # The installation's theme, for the sign-in page (ADR 0018): one of four names.
    "/api/v1/appearance",
    "/api/v1/auth/session",
    "/api/v1/auth/login",
    "/api/v1/auth/setup",
    # Invitation links (ADR 0020): the token is the credential.
    "/api/v1/auth/invitation",
    # Single sign-on (ADR 0033): the provider's round trip is the sign-in.
    "/api/v1/auth/oidc/start",
    "/api/v1/auth/oidc/callback",
    "/api/v1/auth/invitation/accept",
}


def test_every_endpoint_but_health_and_sign_in_requires_a_session(
    anon_client: TestClient,
) -> None:
    app = anon_client.app
    assert isinstance(app, FastAPI)
    checked = 0
    for template, operations in app.openapi()["paths"].items():
        path = re.sub(r"\{[^}]+\}", str(uuid.uuid4()), template)
        for method in operations:
            response = anon_client.request(method.upper(), path)
            if template in PUBLIC:
                assert response.status_code != 401, (method, template)
                continue
            checked += 1
            assert response.status_code == 401, (method, template)
            assert response.headers["content-type"] == "application/problem+json"
    assert checked >= 15


def test_fresh_installation_requires_setup(anon_client: TestClient) -> None:
    session = anon_client.get("/api/v1/auth/session").json()

    assert session == {
        "authenticated": False,
        "username": None,
        "role": None,
        "pending_second_factor": False,
        "needs_second_factor": False,
        "csrf_token": None,
        "setup_required": True,
        "setup_token_required": True,  # preset by the test settings
        "setup_open_seconds": 0,
        "theme": None,
        "via_portal": False,
        "portal_refused": False,
        "sso_name": None,
    }


def test_setup_needs_the_token_and_works_once(anon_client: TestClient) -> None:
    body = {"token": "wrong-token-123456789", "username": "admin", "password": ADMIN[1]}
    assert anon_client.post("/api/v1/auth/setup", json=body).status_code == 403

    body["token"] = SETUP_TOKEN
    assert anon_client.post("/api/v1/auth/setup", json=body).status_code == 200
    body["username"] = "intruder"
    assert anon_client.post("/api/v1/auth/setup", json=body).status_code == 403


def test_setup_rejects_short_passwords(anon_client: TestClient) -> None:
    body = {"token": SETUP_TOKEN, "username": "admin", "password": "short"}

    assert anon_client.post("/api/v1/auth/setup", json=body).status_code == 422


def test_session_cookie_is_http_only_and_strict(anon_client: TestClient) -> None:
    body = {"token": SETUP_TOKEN, "username": ADMIN[0], "password": ADMIN[1]}
    response = anon_client.post("/api/v1/auth/setup", json=body)

    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=strict" in cookie


def test_changes_require_the_csrf_token(client: TestClient) -> None:
    token = client.headers.pop("X-CSRF-Token")
    assert client.put("/api/v1/simulation/faults/disk-full").status_code == 403

    client.headers["X-CSRF-Token"] = "forged"
    assert client.put("/api/v1/simulation/faults/disk-full").status_code == 403

    client.headers["X-CSRF-Token"] = token
    assert client.put("/api/v1/simulation/faults/disk-full").status_code == 200


def test_cross_origin_changes_are_refused(client: TestClient) -> None:
    response = client.put(
        "/api/v1/simulation/faults/disk-full", headers={"Origin": "https://evil.example"}
    )

    assert response.status_code == 403


def test_configured_origin_may_make_changes(database_url: str, clock: FixedClock) -> None:
    settings = make_settings(database_url, allowed_origins=["https://nexus.example"])
    with TestClient(create_app(settings, clock)) as client:
        sign_in(client)
        allowed = client.put(
            "/api/v1/simulation/faults/disk-full", headers={"Origin": "https://nexus.example"}
        )
        other = client.put(
            "/api/v1/simulation/faults/disk-full", headers={"Origin": "https://evil.example"}
        )
    assert allowed.status_code == 200
    assert other.status_code == 403


def test_wrong_password_is_rejected_and_audited(client: TestClient) -> None:
    client.post("/api/v1/auth/logout")
    response = client.post(
        "/api/v1/auth/login", json={"username": ADMIN[0], "password": "not the password"}
    )

    assert response.status_code == 401
    entries = _audit(client)
    denied = [e for e in entries if e["action"] == "login" and e["outcome"] == "denied"]
    assert len(denied) == 1
    assert "not the password" not in str(entries)  # passwords are never logged


def test_repeated_failures_are_throttled(client: TestClient) -> None:
    client.post("/api/v1/auth/logout")
    wrong = {"username": ADMIN[0], "password": "guess-guess-guess"}
    codes = [client.post("/api/v1/auth/login", json=wrong).status_code for _ in range(6)]

    assert codes == [401, 401, 401, 401, 401, 429]
    right = {"username": ADMIN[0], "password": ADMIN[1]}
    assert client.post("/api/v1/auth/login", json=right).status_code == 429


def test_parallel_guesses_cannot_pass_the_limit(client: TestClient) -> None:
    client.post("/api/v1/auth/logout")
    wrong = {"username": ADMIN[0], "password": "guess-guess-guess"}
    with ThreadPoolExecutor(max_workers=10) as pool:
        codes = list(
            pool.map(lambda _: client.post("/api/v1/auth/login", json=wrong).status_code, range(20))
        )

    assert codes.count(401) == 5
    assert codes.count(429) == 15


def test_guessing_many_usernames_is_throttled_per_address(client: TestClient) -> None:
    client.post("/api/v1/auth/logout")
    codes = [
        client.post(
            "/api/v1/auth/login", json={"username": f"user{i}", "password": "guess-guess-guess"}
        ).status_code
        for i in range(25)
    ]

    assert codes == [401] * 20 + [429] * 5


def test_setup_attempts_after_setup_are_not_audited(client: TestClient) -> None:
    body = {"token": "wrong-token-123456789", "username": "intruder", "password": ADMIN[1]}
    for _ in range(10):
        assert client.post("/api/v1/auth/setup", json=body).status_code == 403

    assert not [e for e in _audit(client) if e["actor"] == "intruder"]


def test_wrong_setup_tokens_are_throttled(anon_client: TestClient) -> None:
    body = {"token": "wrong-token-123456789", "username": "admin", "password": ADMIN[1]}
    codes = [anon_client.post("/api/v1/auth/setup", json=body).status_code for _ in range(7)]

    assert codes == [403] * 5 + [429] * 2


def test_logout_ends_the_session(client: TestClient) -> None:
    assert client.post("/api/v1/auth/logout").status_code == 200

    assert client.get("/api/v1/resources").status_code == 401


def test_simulation_changes_are_audited_with_the_user(client: TestClient) -> None:
    client.put("/api/v1/simulation/faults/disk-full")

    entries = client.get("/api/v1/audit").json()["items"]

    change = next(e for e in entries if e["action"] == "simulation_changed")
    assert change["actor"] == ADMIN[0]
    assert change["detail"] == "started fault disk-full"
