"""The address servers in another network reach the console at (a Tailscale name, a
gateway): shown in the agent's command instead of the address the page is open at."""

import pytest
from fastapi.testclient import TestClient

from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from nexus3d.settings import Settings
from tests.support import make_settings, sign_in

TAILNET = "https://nexus3d.tail0123.ts.net"


def test_unset_by_default_and_set_by_an_administrator(client: TestClient) -> None:
    assert client.get("/api/v1/agents/address").json() == {"url": None, "pinned": False}
    saved = client.put("/api/v1/agents/address", json={"url": f"  {TAILNET}/ "})
    assert saved.status_code == 200, saved.text
    assert saved.json() == {"url": TAILNET, "pinned": False}
    assert client.get("/api/v1/agents/address").json()["url"] == TAILNET
    audit = client.get("/api/v1/audit").text
    assert f"servers reach the console at {TAILNET}" in audit
    assert client.put("/api/v1/agents/address", json={"url": ""}).json()["url"] is None


@pytest.mark.parametrize(
    "url",
    [
        "nexus3d.tail0123.ts.net",
        "ftp://nexus.example",
        "https://user:pw@nexus.example",
        "https://nexus.example/api/v1/agents/connect",
        "https://nexus.example?x=1",
        "https://nexus.example:99999",
        "https://nexus\t.example",
        "https://nexus.exämple",
    ],
)
def test_only_an_address_of_the_console_itself(client: TestClient, url: str) -> None:
    response = client.put("/api/v1/agents/address", json={"url": url})
    assert response.status_code == 422, response.text
    assert client.get("/api/v1/agents/address").json()["url"] is None


def test_the_operator_can_fix_it(database_url: str, clock: FixedClock) -> None:
    settings = make_settings(database_url, agent_url=f"{TAILNET}/")
    with TestClient(create_app(settings, clock)) as client:
        sign_in(client)
        assert client.get("/api/v1/agents/address").json() == {"url": TAILNET, "pinned": True}
        refused = client.put("/api/v1/agents/address", json={"url": "https://other.example"})
        assert refused.status_code == 409 and "NEXUS3D_AGENT_URL" in refused.text


def test_a_wrong_operator_setting_stops_the_start(database_url: str) -> None:
    with pytest.raises(ValueError, match="NEXUS3D_AGENT_URL"):
        Settings.model_validate({"database_url": database_url, "agent_url": "nexus.example"})
