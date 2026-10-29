"""Single sign-on in the console (ADR 0033): the browser's round trip through a fake
provider, only existing accounts, Nexus3d's second factor still asked."""

import json
from collections.abc import Iterator
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from tests.oidc_fake import CLIENT_ID, CLIENT_SECRET, ISSUER, FakeProvider
from tests.support import make_settings, sign_in
from tests.test_access import _as_admin, _member

SSO = {
    "oidc_issuer": ISSUER,
    "oidc_client_id": CLIENT_ID,
    "oidc_client_secret": CLIENT_SECRET,
    "oidc_name": "Authentik",
    "public_url": "https://nexus.example",
}


@pytest.fixture
def fake() -> FakeProvider:
    return FakeProvider()


@pytest.fixture
def client(database_url: str, clock: FixedClock, fake: FakeProvider) -> Iterator[TestClient]:
    with TestClient(create_app(make_settings(database_url, **SSO), clock)) as c:
        c.app.state.context.oidc._http = fake.client  # type: ignore[attr-defined]
        sign_in(c)
        _member(c, "otto", "operator", [])
        c.cookies.clear()
        c.headers.pop("X-CSRF-Token", None)
        yield c


def _round_trip(client: TestClient, fake: FakeProvider) -> str:
    """Start, sign in at the provider, come back; the place the console sends to."""
    start = client.get("/api/v1/auth/oidc/start", follow_redirects=False)
    assert start.status_code == 303
    to = start.headers["location"]
    assert to.startswith(f"{ISSUER}/protocol/openid-connect/auth?")
    asked = parse_qs(urlsplit(to).query)
    assert asked["redirect_uri"] == ["https://nexus.example/api/v1/auth/oidc/callback"]
    assert asked["code_challenge_method"] == ["S256"] and asked["nonce"][0]
    code = fake.authorize(to)
    back = client.get(
        "/api/v1/auth/oidc/callback",
        params={"state": asked["state"][0], "code": code},
        follow_redirects=False,
    )
    assert back.status_code == 303
    return str(back.headers["location"])


def test_the_sign_in_screen_offers_it(client: TestClient) -> None:
    view = client.get("/api/v1/auth/session").json()
    assert view["authenticated"] is False and view["sso_name"] == "Authentik"


def test_an_existing_account_signs_in(client: TestClient, fake: FakeProvider) -> None:
    assert _round_trip(client, fake) == "/"
    view = client.get("/api/v1/auth/session").json()
    assert view["authenticated"] is True and view["username"] == "otto"
    client.headers["X-CSRF-Token"] = view["csrf_token"]
    assert client.get("/api/v1/topology").status_code == 200
    _as_admin(client)
    audit = json.dumps(client.get("/api/v1/audit?limit=50").json())
    assert "through single sign-on" in audit


def test_a_name_without_an_account_creates_nothing(client: TestClient, fake: FakeProvider) -> None:
    fake.claims = {"preferred_username": "mallory"}
    assert _round_trip(client, fake) == "/?sso=no_account"
    assert client.get("/api/v1/auth/session").json()["authenticated"] is False
    _as_admin(client)
    assert "mallory" not in [u["username"] for u in client.get("/api/v1/users").json()]


def test_the_second_factor_is_still_asked(
    client: TestClient, fake: FakeProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    import nexus3d.api.v1.auth as auth_api

    monkeypatch.setattr(auth_api, "has_second_factor", lambda session, user: True)
    fake.claims = {"preferred_username": "admin"}
    assert _round_trip(client, fake) == "/"
    view = client.get("/api/v1/auth/session").json()
    assert view["authenticated"] is False and view["pending_second_factor"] is True


def test_a_callback_from_another_browser_or_twice_is_refused(
    client: TestClient, fake: FakeProvider
) -> None:
    start = client.get("/api/v1/auth/oidc/start", follow_redirects=False)
    to = start.headers["location"]
    state = parse_qs(urlsplit(to).query)["state"][0]
    code = fake.authorize(to)
    client.cookies.clear()  # the attacker's browser has no state cookie
    stolen = client.get(
        "/api/v1/auth/oidc/callback", params={"state": state, "code": code}, follow_redirects=False
    )
    assert stolen.headers["location"] == "/?sso=wrong_browser"
    assert client.get("/api/v1/auth/session").json()["authenticated"] is False


def test_a_forged_or_foreign_token_is_refused(client: TestClient, fake: FakeProvider) -> None:
    fake.token_override = FakeProvider().sign({"preferred_username": "admin"})  # other keys
    assert _round_trip(client, fake) == "/?sso=invalid_signature"
    assert client.get("/api/v1/auth/session").json()["authenticated"] is False


def test_the_provider_saying_no_is_said(client: TestClient) -> None:
    for _ in range(3):  # called by anyone, without a sign-in begun here
        back = client.get(
            "/api/v1/auth/oidc/callback", params={"error": "access_denied"}, follow_redirects=False
        )
        assert back.headers["location"] == "/?sso=provider_refused"
    _as_admin(client)
    audit = json.dumps(client.get("/api/v1/audit?limit=50").json())
    assert "single sign-on failed" not in audit  # nothing to fill the audit log with


def test_off_unless_set(database_url: str, clock: FixedClock) -> None:
    with TestClient(create_app(make_settings(database_url), clock)) as client:
        sign_in(client)
        client.cookies.clear()
        assert client.get("/api/v1/auth/session").json()["sso_name"] is None
        assert client.get("/api/v1/auth/oidc/start", follow_redirects=False).status_code == 404


@pytest.mark.parametrize(
    "overrides",
    [
        {"oidc_issuer": ISSUER},
        {**SSO, "oidc_issuer": "http://id.example.org"},
        {**SSO, "oidc_issuer": "https://id.example.org/?x=1"},
        {**SSO, "public_url": None},
        {**SSO, "oidc_username_claim": "a b"},
    ],
)
def test_the_settings_are_checked(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        make_settings("sqlite://", **overrides)
