"""Themes (ADR 0018): each account's own, the installation's default, also before
signing in, and in exports."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from tests.support import make_settings, sign_in
from tests.test_access import _as, _as_admin, _group, _member


@pytest.fixture
def client(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    with TestClient(create_app(make_settings(database_url), clock)) as c:
        sign_in(c)
        yield c


def test_each_account_has_its_own_theme(client: TestClient) -> None:
    assert client.get("/api/v1/auth/session").json()["theme"] is None
    assert client.put("/api/v1/account/theme", json={"theme": "holo"}).status_code == 204
    assert client.get("/api/v1/auth/session").json()["theme"] == "holo"

    _member(client, "vera", "viewer", [_group(client, "all", None)])
    _as(client, "vera")
    assert client.get("/api/v1/auth/session").json()["theme"] is None  # not the admin's
    assert client.put("/api/v1/account/theme", json={"theme": "mono"}).status_code == 204
    assert client.get("/api/v1/auth/session").json()["theme"] == "mono"
    assert client.put("/api/v1/account/theme", json={"theme": "pink"}).status_code == 422
    assert client.put("/api/v1/account/theme", json={"theme": None}).status_code == 204
    assert client.get("/api/v1/auth/session").json()["theme"] is None
    _as_admin(client)
    assert client.get("/api/v1/auth/session").json()["theme"] == "holo"


def test_the_installations_theme_is_known_before_signing_in(client: TestClient) -> None:
    assert client.get("/api/v1/appearance").json() == {"theme_default": None}
    response = client.put("/api/v1/settings/appearance", json={"theme_default": "miniature"})
    assert response.status_code == 200
    assert response.json()["appearance"] == {"theme_default": "miniature"}
    client.cookies.clear()
    assert client.get("/api/v1/appearance").json() == {"theme_default": "miniature"}


def test_only_administrators_set_the_installations_theme(client: TestClient) -> None:
    _member(client, "otto", "operator", [_group(client, "all", None)])
    _as(client, "otto")
    response = client.put("/api/v1/settings/appearance", json={"theme_default": "mono"})
    assert response.status_code == 403
    assert client.get("/api/v1/settings").json()["appearance"] == {"theme_default": None}


def test_the_installations_theme_travels_with_an_export(client: TestClient) -> None:
    assert "theme_default" not in client.get("/api/v1/settings/export").text
    client.put("/api/v1/settings/appearance", json={"theme_default": "holo"})
    exported = client.get("/api/v1/settings/export").text
    assert "theme_default: holo" in exported
    client.put("/api/v1/settings/appearance", json={"theme_default": None})
    preview = client.post("/api/v1/settings/import/preview", json={"content": exported}).json()
    assert "theme: automatic → holo" in preview["settings"]
