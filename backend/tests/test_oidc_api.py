"""Single sign-on in the console (ADR 0033): an account's owner links the provider
identity while signed in; only that identity (issuer and subject) signs in later,
never a name the provider sends; Nexus3d's second factor is still asked."""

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
from tests.test_access import _as, _as_admin, _member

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


def _round_trip(client: TestClient, fake: FakeProvider, *, link: bool = False) -> str:
    """Start, sign in at the provider, come back; where the console sends the browser."""
    start = client.get(
        "/api/v1/auth/oidc/start", params={"link": "true"} if link else {}, follow_redirects=False
    )
    assert start.status_code == 303, start.text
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


def _link_otto(client: TestClient, fake: FakeProvider) -> None:
    _as(client, "otto")  # with the password
    assert _round_trip(client, fake, link=True) == "/?sso=linked"
    assert client.get("/api/v1/account").json()["sso_linked"] is True
    client.cookies.clear()
    client.headers.pop("X-CSRF-Token", None)


def _audit(client: TestClient) -> str:
    _as_admin(client)
    return json.dumps(client.get("/api/v1/audit?limit=100").json())


def test_the_sign_in_screen_offers_it(client: TestClient) -> None:
    view = client.get("/api/v1/auth/session").json()
    assert view["authenticated"] is False and view["sso_name"] == "Authentik"


def test_an_identity_signs_in_only_after_its_owner_linked_it(
    client: TestClient, fake: FakeProvider
) -> None:
    assert _round_trip(client, fake) == "/?sso=not_linked"
    assert client.get("/api/v1/auth/session").json()["authenticated"] is False
    _link_otto(client, fake)
    assert _round_trip(client, fake) == "/"
    view = client.get("/api/v1/auth/session").json()
    assert view["authenticated"] is True and view["username"] == "otto"
    client.headers["X-CSRF-Token"] = view["csrf_token"]
    assert client.get("/api/v1/topology").status_code == 200
    audit = _audit(client)
    assert "single sign-on linked" in audit and "through single sign-on" in audit


def test_a_name_at_the_provider_signs_in_nobody(client: TestClient, fake: FakeProvider) -> None:
    """Review: users can often rename themselves at the provider; naming oneself
    "admin" there must not sign in Nexus3d's admin."""
    fake.claims = {"preferred_username": "admin", "sub": "intruder"}
    assert _round_trip(client, fake) == "/?sso=not_linked"
    fake.claims = {"preferred_username": "otto", "sub": "u1"}
    _link_otto(client, fake)
    fake.claims = {"preferred_username": "admin", "sub": "u1"}  # otto renamed himself
    assert _round_trip(client, fake) == "/"
    assert client.get("/api/v1/auth/session").json()["username"] == "otto"


def test_one_identity_links_one_account(client: TestClient, fake: FakeProvider) -> None:
    _link_otto(client, fake)
    _as_admin(client)
    assert _round_trip(client, fake, link=True) == "/?sso=linked_elsewhere"
    assert client.get("/api/v1/account").json()["sso_linked"] is False


def test_linking_needs_a_signed_in_account(client: TestClient) -> None:
    start = client.get("/api/v1/auth/oidc/start", params={"link": "true"}, follow_redirects=False)
    assert start.status_code == 401


def test_unlinking_ends_it(client: TestClient, fake: FakeProvider) -> None:
    _link_otto(client, fake)
    _as(client, "otto")
    assert client.post("/api/v1/account/sso/unlink").status_code == 204
    client.cookies.clear()
    client.headers.pop("X-CSRF-Token", None)
    assert _round_trip(client, fake) == "/?sso=not_linked"


def test_the_second_factor_is_still_asked(
    client: TestClient, fake: FakeProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    import nexus3d.api.v1.auth as auth_api

    _link_otto(client, fake)
    monkeypatch.setattr(auth_api, "has_second_factor", lambda session, user: True)
    assert _round_trip(client, fake) == "/"
    view = client.get("/api/v1/auth/session").json()
    assert view["authenticated"] is False and view["pending_second_factor"] is True


def test_a_callback_from_another_browser_is_refused_and_not_audited(
    client: TestClient, fake: FakeProvider
) -> None:
    """Review: any cookie made the callback write an audit entry; now only a flow this
    browser sealed does."""
    _link_otto(client, fake)
    start = client.get("/api/v1/auth/oidc/start", follow_redirects=False)
    to = start.headers["location"]
    state = parse_qs(urlsplit(to).query)["state"][0]
    code = fake.authorize(to)
    client.cookies.clear()
    for cookie in (None, "x", "nexus3d-sealed:forged"):
        if cookie:
            client.cookies.set("nexus3d_oidc", cookie, path="/api/v1/auth/oidc")
        stolen = client.get(
            "/api/v1/auth/oidc/callback", params={"state": state, "code": code},
            follow_redirects=False,
        )  # fmt: skip
        assert stolen.headers["location"] == "/?sso=wrong_browser"
        client.cookies.clear()
    assert client.get("/api/v1/auth/session").json()["authenticated"] is False
    assert "single sign-on failed" not in _audit(client)


def test_a_forged_token_is_refused_and_audited(client: TestClient, fake: FakeProvider) -> None:
    _link_otto(client, fake)
    fake.token_override = FakeProvider().sign({"sub": "u1"})  # other keys
    assert _round_trip(client, fake) == "/?sso=invalid_signature"
    assert client.get("/api/v1/auth/session").json()["authenticated"] is False
    assert "single sign-on failed (invalid_signature)" in _audit(client)


def test_off_unless_set(database_url: str, clock: FixedClock) -> None:
    with TestClient(create_app(make_settings(database_url), clock)) as client:
        sign_in(client)
        assert client.get("/api/v1/account").json()["sso_name"] is None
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
    ],
)
def test_the_settings_are_checked(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        make_settings("sqlite://", **overrides)
