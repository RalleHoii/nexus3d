"""ntfy and Gotify channels (ADR 0023 addendum): where they may send, what they send."""

import asyncio
import json
from collections.abc import Iterator

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient

from nexus3d.alerts import channels as ch
from nexus3d.alerts.models import ChannelKind, MessageKind
from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from tests.support import make_settings, sign_in

TOKEN = "testtoken-0000"
OWN = "push.example.org"


@pytest.fixture
def client(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    settings = make_settings(database_url, alert_webhook_hosts=[OWN])
    with TestClient(create_app(settings, clock)) as c:
        sign_in(c)
        yield c


def _message(title: str, *, urgent: bool = True, link: str | None = None) -> ch.Message:
    return ch.compose(
        MessageKind.FIRING if urgent else MessageKind.RESOLVED, rule="outages", title=title,
        status="down", zones=["home"], since=None, simulated=False, link=link,
    )  # fmt: skip


@pytest.mark.parametrize(
    ("kind", "url", "allowed"),
    [
        (ChannelKind.NTFY, "https://ntfy.sh/nexus-alerts-7f3", True),
        (ChannelKind.NTFY, "http://ntfy.sh/topic", False),  # the public server over https only
        (ChannelKind.NTFY, "https://ntfy.sh:8443/topic", False),
        (ChannelKind.NTFY, "https://ntfy.sh/", False),  # no topic
        (ChannelKind.NTFY, "https://ntfy.sh/a/b", False),
        (ChannelKind.NTFY, "https://ntfy.sh/topic?auth=x", False),
        (ChannelKind.NTFY, "https://ntfy.example.org/topic", False),  # not allowed by the operator
        (ChannelKind.NTFY, f"http://{OWN}/topic", True),  # allowed: also plain HTTP
        (ChannelKind.NTFY, "https://user:pw@ntfy.sh/topic", False),
        (ChannelKind.GOTIFY, f"https://{OWN}", True),
        (ChannelKind.GOTIFY, f"https://{OWN}/gotify/", True),
        (ChannelKind.GOTIFY, "https://ntfy.sh", False),  # Gotify has no public default
        (ChannelKind.GOTIFY, "https://gotify.example.org", False),
        (ChannelKind.GOTIFY, f"https://{OWN}/a?b", False),
        (ChannelKind.GOTIFY, "file:///etc/passwd", False),
        (ChannelKind.GOTIFY, f"https://{OWN}:abc", False),  # review: stored, failed at sending
        (ChannelKind.GOTIFY, f"https://{OWN}:99999", False),
        (ChannelKind.GOTIFY, f"https://{OWN}:0", False),
        (ChannelKind.GOTIFY, f"https://{OWN}:8443", True),
    ],
)
def test_where_a_push_channel_may_send(kind: ChannelKind, url: str, allowed: bool) -> None:
    if allowed:
        assert ch.check_settings(kind, {"url": url}, {OWN})["url"] in (url, url.rstrip("/"))
    else:
        with pytest.raises(ValueError):
            ch.check_settings(kind, {"url": url}, {OWN})


def test_push_messages_are_plain_with_the_link_and_the_token_in_a_header() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200)

    link = "https://nexus.example/#/incident/01a172b1-3f56-70ca-b327-c993632a9d99"

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            urgent = _message("postgres‮ **down** ünïcode", link=link)
            await ch.send(ChannelKind.NTFY, {"url": "https://ntfy.sh/alerts"}, None, urgent, http)
            await ch.send(ChannelKind.NTFY, {"url": f"https://{OWN}/a"}, TOKEN, urgent, http)
            calm = _message("postgres", urgent=False)
            await ch.send(ChannelKind.GOTIFY, {"url": f"https://{OWN}"}, TOKEN, calm, http)

    asyncio.run(run())
    public, own, gotify = seen
    assert str(public.url) == "https://ntfy.sh/" and "authorization" not in public.headers
    body = json.loads(public.content)
    assert body["topic"] == "alerts" and body["priority"] == 4 and body["click"] == link
    assert "‮" not in body["title"] and "ünïcode" in body["title"]
    assert "markdown" not in body and body["message"].endswith(f"Open: {link}")
    assert own.headers["authorization"] == f"Bearer {TOKEN}" and str(own.url) == f"https://{OWN}/"
    assert str(gotify.url) == f"https://{OWN}/message"
    assert gotify.headers["x-gotify-key"] == TOKEN and TOKEN not in str(gotify.url)
    sent = json.loads(gotify.content)
    assert (
        sent["priority"] == 4 and sent["extras"]["client::display"]["contentType"] == "text/plain"
    )
    assert "client::notification" not in sent["extras"]  # no link without an address


def test_push_channels_in_the_console(client: TestClient) -> None:
    ntfy = {"name": "phone", "kind": "ntfy", "settings": {"url": "https://ntfy.sh/nexus-7f3"}}
    added = client.post("/api/v1/alerts/channels", json=ntfy)
    assert added.status_code == 201, added.text  # a public topic needs no token
    assert added.json()["secret_set"] is False
    gotify = {"name": "gotify", "kind": "gotify", "settings": {"url": f"https://{OWN}"}}
    assert client.post("/api/v1/alerts/channels", json=gotify).status_code == 422  # token needed
    response = client.post("/api/v1/alerts/channels", json=gotify | {"secret": TOKEN})
    assert response.status_code == 201, response.text
    channel = response.json()
    assert channel["secret_set"] is True and TOKEN not in response.text
    elsewhere = gotify | {"settings": {"url": f"https://{OWN}/other"}}
    moved = client.put(f"/api/v1/alerts/channels/{channel['id']}", json=elsewhere)
    assert moved.status_code == 422 and "token again" in moved.json()["detail"]
    blocked = ntfy | {"name": "evil", "settings": {"url": "https://ntfy.example.org/x"}}
    assert client.post("/api/v1/alerts/channels", json=blocked).status_code == 422
