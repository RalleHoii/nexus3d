"""Push notifications to browsers (ADR 0034): who may subscribe what, what is sent to
whom, and that nothing but the push services is contacted."""

import json
from collections.abc import Iterator
from typing import Any

import httpx2 as httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from nexus3d.api.security import scope_of
from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from nexus3d.preferences.models import SettingRow
from nexus3d.preferences.store import PUSH_KEY
from nexus3d.push.service import PushService
from nexus3d.push.webpush import b64, decrypt
from tests.support import make_settings, sign_in
from tests.test_access import _as, _as_admin, _member

FCM = "https://fcm.googleapis.com/fcm/send/"


class Browser:
    def __init__(self, name: str) -> None:
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.auth = b"0123456789abcdef"
        self.endpoint = FCM + name

    def subscription(self) -> dict[str, Any]:
        public = self.key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
        return {"endpoint": self.endpoint, "expirationTime": None,
                "keys": {"p256dh": b64(public), "auth": b64(self.auth)}}  # fmt: skip

    def read(self, request: httpx.Request) -> dict[str, str]:
        message: dict[str, str] = json.loads(decrypt(request.content, self.key, self.auth))
        return message


@pytest.fixture
def client(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    settings = make_settings(database_url, public_url="https://nexus.example")
    with TestClient(create_app(settings, clock)) as c:
        sign_in(c)
        yield c


def _service(client: TestClient) -> PushService:
    service: PushService = client.app.state.context.push  # type: ignore[attr-defined]
    return service


def _capture(client: TestClient, status: int = 201) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status)

    _service(client)._http = lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return seen


def _watcher(client: TestClient, http: Any) -> PushService:
    """A push service of its own on the console's database: the console's own loop
    reacts to every evaluation, so the test decides when this one looks."""
    context = client.app.state.context  # type: ignore[attr-defined]
    return PushService(context.session_factory, context.clock, context.vault, scope_of,
                       subject="https://nexus.example", http=http)  # fmt: skip


def _tick(client: TestClient, service: PushService) -> None:
    portal = client.portal
    assert portal is not None
    portal.call(service.tick)


@pytest.mark.parametrize(
    "endpoint",
    ["https://evil.example/push", "http://fcm.googleapis.com/x", "https://169.254.169.254/x",
     "https://fcm.googleapis.com.evil.example/x"],
)  # fmt: skip
def test_only_push_services_can_be_subscribed(client: TestClient, endpoint: str) -> None:
    body = Browser("a").subscription() | {"endpoint": endpoint}
    assert client.post("/api/v1/push/subscriptions", json=body).status_code == 422


def test_keys_are_checked_and_the_vapid_key_is_sealed(client: TestClient) -> None:
    info = client.get("/api/v1/push").json()
    assert info["subscriptions"] == 0 and len(info["public_key"]) == 87
    bad = Browser("a").subscription()
    bad["keys"]["p256dh"] = b64(b"\x04" + b"\x01" * 64)
    assert client.post("/api/v1/push/subscriptions", json=bad).status_code == 422
    context = client.app.state.context  # type: ignore[attr-defined]
    with context.session_factory() as session:
        stored = session.get(SettingRow, PUSH_KEY).value
    assert "PRIVATE KEY" not in stored  # sealed at rest


def test_a_new_incident_reaches_the_browsers_of_those_who_see_it(client: TestClient) -> None:
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(201)

    watcher = _watcher(client, lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    admin = Browser("admin")
    assert client.post("/api/v1/push/subscriptions", json=admin.subscription()).status_code == 204
    _member(client, "vera", "viewer", [])  # no group: she sees no zone
    _as(client, "vera")
    vera = Browser("vera")
    assert client.post("/api/v1/push/subscriptions", json=vera.subscription()).status_code == 204
    _as_admin(client)
    _tick(client, watcher)  # what is open now is not news
    assert sent == []
    assert client.put("/api/v1/simulation/faults/database-outage").status_code == 200
    _tick(client, watcher)
    to = {str(r.url): r for r in sent}
    assert admin.endpoint in to and vera.endpoint not in to  # nothing of it is hers
    request = to[admin.endpoint]
    assert request.headers["content-encoding"] == "aes128gcm"
    assert request.headers["authorization"].startswith("vapid t=")
    message = admin.read(request)
    assert message["title"].startswith("Nexus3d: ") and message["url"].startswith("/#/incident/")
    assert b"postgres" not in request.content  # end-to-end encrypted
    _tick(client, watcher)
    assert len(sent) == 1  # once
    # The demo's database outage joins the open "backup degraded" incident: an open
    # incident that got worse is news too.
    assert message["title"].startswith("Nexus3d: postgres down")


def test_a_browser_that_left_is_forgotten(client: TestClient) -> None:
    sent = _capture(client, status=410)
    browser = Browser("gone")
    client.post("/api/v1/push/subscriptions", json=browser.subscription())
    result = client.post("/api/v1/push/test").json()
    assert result == {"sent": 0, "failed": ["gone"]} and len(sent) == 1
    assert client.get("/api/v1/push").json()["subscriptions"] == 0


def test_one_unsubscribes_only_ones_own(client: TestClient) -> None:
    _capture(client)
    browser = Browser("mine")
    client.post("/api/v1/push/subscriptions", json=browser.subscription())
    _member(client, "otto", "operator", [])
    _as(client, "otto")
    assert (
        client.post("/api/v1/push/unsubscribe", json={"endpoint": browser.endpoint}).status_code
        == 204
    )
    _as_admin(client)
    assert client.get("/api/v1/push").json()["subscriptions"] == 1
    assert (
        client.post("/api/v1/push/unsubscribe", json={"endpoint": browser.endpoint}).status_code
        == 204
    )
    assert client.get("/api/v1/push").json()["subscriptions"] == 0


def test_ten_browsers_per_account(client: TestClient) -> None:
    for i in range(10):
        assert (
            client.post(
                "/api/v1/push/subscriptions", json=Browser(f"b{i}").subscription()
            ).status_code
            == 204
        )
    assert (
        client.post("/api/v1/push/subscriptions", json=Browser("b10").subscription()).status_code
        == 409
    )


def test_signing_out_ends_this_browsers_subscription(client: TestClient) -> None:
    """Review: on a shared browser the next person kept receiving the previous one's
    incidents."""
    _capture(client)
    client.post("/api/v1/push/subscriptions", json=Browser("shared").subscription())
    assert client.get("/api/v1/push").json()["subscriptions"] == 1
    assert client.post("/api/v1/auth/logout").status_code == 200
    _as_admin(client)
    assert client.get("/api/v1/push").json()["subscriptions"] == 0
