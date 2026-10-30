"""Sign-in through a portal (forward auth, ADR 0033): only with the proxy's secret,
only existing accounts, the portal stays in charge."""

import json
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

import nexus3d.api.v1.incidents as incidents_api
from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from tests.support import make_settings, sign_in
from tests.test_access import _as_admin, _member

SECRET = "x" * 40  # a made-up value
PORTAL = {"X-Nexus3d-Proxy-Secret": SECRET}


def _portal(name: str | None, secret: str = SECRET) -> dict[str, str]:
    headers = {"X-Nexus3d-Proxy-Secret": secret}
    if name is not None:
        headers["Remote-User"] = name
    return headers


@pytest.fixture
def client(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    settings = make_settings(
        database_url, forward_auth_header="Remote-User", forward_auth_secret=SECRET
    )
    with TestClient(create_app(settings, clock)) as c:
        sign_in(c)  # the first account, with a password
        _member(c, "otto", "operator", [])
        c.cookies.clear()
        c.headers.pop("X-CSRF-Token", None)
        yield c


def _audit(client: TestClient) -> str:
    _as_admin(client)
    text = json.dumps(client.get("/api/v1/audit?limit=50").json())
    client.cookies.clear()
    client.headers.pop("X-CSRF-Token", None)
    return text


@pytest.mark.parametrize(
    "overrides",
    [
        {"forward_auth_header": "Remote-User"},
        {"forward_auth_secret": SECRET},
        {"forward_auth_header": "Remote-User", "forward_auth_secret": "short"},
        {"forward_auth_header": "Cookie", "forward_auth_secret": SECRET},
        {"forward_auth_header": "Remote User", "forward_auth_secret": SECRET},
    ],
)
def test_the_settings_are_checked(overrides: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        make_settings("sqlite://", **overrides)


def test_the_portal_signs_in_an_existing_account(client: TestClient) -> None:
    view = client.get("/api/v1/auth/session", headers=_portal("otto")).json()
    assert view["authenticated"] is True and view["username"] == "otto"
    assert view["via_portal"] is True and view["role"] == "operator"
    client.headers["X-CSRF-Token"] = view["csrf_token"]
    # Later requests carry the cookie and come through the portal again.
    assert client.get("/api/v1/topology", headers=_portal("otto")).status_code == 200
    assert "through the sign-in portal" in _audit(client)


@pytest.mark.parametrize(
    "headers",
    [{"Remote-User": "otto"}, _portal("otto", "y" * 40), _portal(None), _portal("otto otto")],
)
def test_without_the_secret_or_a_name_nobody_is_signed_in(
    client: TestClient, headers: dict[str, str]
) -> None:
    view = client.get("/api/v1/auth/session", headers=headers).json()
    assert view["authenticated"] is False
    assert client.get("/api/v1/topology", headers=headers).status_code == 401


def test_a_name_without_an_account_creates_nothing(client: TestClient) -> None:
    view = client.get("/api/v1/auth/session", headers=_portal("mallory")).json()
    assert view["authenticated"] is False and view["portal_refused"] is True
    audit = _audit(client)
    assert "the portal named no active account" in audit and "mallory" not in audit
    _as_admin(client)
    names = [u["username"] for u in client.get("/api/v1/users").json()]
    assert "mallory" not in names


def test_the_portal_stays_in_charge(client: TestClient) -> None:
    view = client.get("/api/v1/auth/session", headers=_portal("otto")).json()
    assert view["authenticated"] is True
    # Without the portal (e.g. the port reached directly), its session does not hold.
    assert client.get("/api/v1/topology").status_code == 401
    # The portal names someone else: otto's session ends, the admin is signed in.
    other = client.get("/api/v1/auth/session", headers=_portal("admin")).json()
    assert other["username"] == "admin" and other["via_portal"] is True
    assert client.get("/api/v1/topology", headers=_portal("otto")).status_code == 401


def test_a_password_session_is_ended_when_the_portal_names_another(client: TestClient) -> None:
    _as_admin(client)  # signed in with the password
    assert client.get("/api/v1/topology").status_code == 200  # no portal headers: fine
    assert client.get("/api/v1/topology", headers=_portal("otto")).status_code == 401


def test_the_portals_second_factor_counts(database_url: str, clock: FixedClock) -> None:
    settings = make_settings(
        database_url,
        forward_auth_header="Remote-User",
        forward_auth_secret=SECRET,
        require_2fa_admins=True,
    )
    with TestClient(create_app(settings, clock)) as client:
        sign_in(client)
        client.cookies.clear()
        client.headers.pop("X-CSRF-Token", None)
        view = client.get("/api/v1/auth/session", headers=_portal("admin")).json()
        assert view["authenticated"] is True and view["needs_second_factor"] is False
        assert client.get("/api/v1/topology", headers=_portal("admin")).status_code == 200
        # Review: the live stream closed at once for such a session.
        context = client.app.state.context  # type: ignore[attr-defined]
        viewer = incidents_api._viewer(context, client.cookies["nexus3d_session"])
        assert viewer() is not None


def test_off_unless_set(database_url: str, clock: FixedClock) -> None:
    with TestClient(create_app(make_settings(database_url), clock)) as client:
        sign_in(client)
        client.cookies.clear()
        view = client.get("/api/v1/auth/session", headers=_portal("admin")).json()
        assert view["authenticated"] is False and view["portal_refused"] is False


def test_a_second_user_header_counts_for_nobody(client: TestClient) -> None:
    """A proxy that appends its header to one the browser sent: neither value counts."""
    twice = [("X-Nexus3d-Proxy-Secret", SECRET), ("Remote-User", "admin"), ("Remote-User", "otto")]
    view = client.get("/api/v1/auth/session", headers=twice).json()
    assert view["authenticated"] is False
    joined = client.get("/api/v1/auth/session", headers=_portal("admin, otto")).json()
    assert joined["authenticated"] is False
