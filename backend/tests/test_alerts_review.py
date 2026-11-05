"""Findings of the independent review of stage 2c (alerts), each demonstrated before
it was fixed. Numbers follow the review."""

import asyncio
import json
import logging
import socket
import sqlite3
import uuid
from collections.abc import Iterator
from typing import Any

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient

from nexus3d.alerts import channels as ch
from nexus3d.alerts.models import ChannelKind
from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from tests.smtp_sink import SmtpSink
from tests.support import make_settings, sign_in
from tests.test_access import _as, _as_admin, _group, _member
from tests.test_alerts import (
    SLACK,
    TOKEN,
    _email,
    _fault,
    _later,
    _message,
    _rule,
    _service,
    _subjects,
    _tick,
)


@pytest.fixture
def sink() -> SmtpSink:
    return SmtpSink().run_in_thread()


@pytest.fixture
def client(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    settings = make_settings(database_url, alert_interval_seconds=300)
    with TestClient(create_app(settings, clock)) as c:
        sign_in(c)
        yield c


def _hooks(client: TestClient, fail_first: int = 0) -> list[str]:
    """Slack deliveries go to a mock; the first lines of what it received (the first
    ``fail_first`` calls answer 500)."""
    texts: list[str] = []
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] <= fail_first:
            return httpx.Response(500)
        texts.append(json.loads(request.content)["text"].split("\n")[0])
        return httpx.Response(200)

    _service(client)._http = lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return texts


def _slack(client: TestClient, name: str = "chat") -> str:
    created = client.post(
        "/api/v1/alerts/channels", json={"name": name, "kind": "slack", "secret": SLACK}
    )
    assert created.status_code == 201, created.text
    channel_id: str = created.json()["id"]
    return channel_id


def _kinds(texts: list[str]) -> list[str]:
    return [t.split(":")[0] for t in texts]


# 1


def test_1_a_kept_password_is_not_sent_to_another_server(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    logins: list[tuple[str, int, str, str]] = []

    class FakeSMTP:
        def __init__(self, _address: str, host: str, port: int, *_: Any) -> None:
            self.host, self.port = host, port

        def __enter__(self) -> "FakeSMTP":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def starttls(self, **_: Any) -> None:
            return None

        def login(self, user: str, password: str) -> None:
            logins.append((self.host, self.port, user, password))

        def send_message(self, _mail: object) -> None:
            return None

    monkeypatch.setattr(ch, "GuardedSMTP", FakeSMTP)
    # The mail server's name stands for a public address (TEST-NET-1, RFC 5737).
    real = socket.getaddrinfo
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, *a, **kw: (
            [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.25", a[0]))]
            if host == "mail.example.org"
            else real(host, *a, **kw)
        ),
    )
    settings = {
        "host": "mail.example.org",
        "port": 587,
        "tls": "starttls",
        "sender": "a@example.org",
        "recipients": ["b@example.org"],
        "username": "nexus",
    }
    body = {"name": "mail", "kind": "email", "settings": settings, "secret": "s3cret-pw"}
    channel = client.post("/api/v1/alerts/channels", json=body).json()["id"]
    for change in ({"host": "attacker.example"}, {"port": 2525}, {"username": "other"}):
        moved = {"name": "mail", "kind": "email", "settings": {**settings, **change}}
        refused = client.put(f"/api/v1/alerts/channels/{channel}", json=moved)
        assert refused.status_code == 422 and "password again" in refused.json()["detail"]
    client.post(f"/api/v1/alerts/channels/{channel}/test")
    assert logins == [("mail.example.org", 587, "nexus", "s3cret-pw")]
    # With the password entered again, the move is fine; other changes keep it.
    moved = {**body, "settings": {**settings, "host": "mail2.example.org"}, "secret": "new-pw"}
    assert client.put(f"/api/v1/alerts/channels/{channel}", json=moved).status_code == 200
    renamed = {"name": "mail2", "kind": "email", "settings": moved["settings"]}
    assert client.put(f"/api/v1/alerts/channels/{channel}", json=renamed).status_code == 200


# 2


def test_2_the_http_client_does_not_log_secrets(caplog: pytest.LogCaptureFixture) -> None:
    async def run() -> None:
        transport = httpx.MockTransport(lambda _: httpx.Response(200))
        async with httpx.AsyncClient(transport=transport) as http:
            await ch.send(ChannelKind.TELEGRAM, {"chat_id": "1"}, TOKEN, _message("x"), http)
            await ch.send(ChannelKind.SLACK, {}, SLACK, _message("x"), http)

    with caplog.at_level(logging.DEBUG):
        asyncio.run(run())
    assert TOKEN not in caplog.text and SLACK not in caplog.text


# 3


def test_3_a_resolution_never_overtakes_its_alert(client: TestClient, clock: FixedClock) -> None:
    texts = _hooks(client, fail_first=1)
    _rule(client, [_slack(client)], delay_seconds=0)
    _fault(client, "certificate-expired")
    _tick(client)  # the alert fails once and waits 30 s
    _later(clock, 5)
    _fault(client, "certificate-expired", on=False)
    _tick(client)  # the resolution waits for it
    assert texts == []
    _later(clock, 60)
    _tick(client)
    assert _kinds(texts) == ["[Nexus3d] ALERT", "[Nexus3d] RESOLVED"]


# 4


def test_4_no_resolution_where_the_alert_never_went(
    client: TestClient, clock: FixedClock, sink: SmtpSink
) -> None:
    texts = _hooks(client)
    mail = _email(client, sink)
    rule = _rule(client, [mail], delay_seconds=0)
    _fault(client, "certificate-expired")
    _tick(client)
    chat = _slack(client)
    body = {
        "name": "outages",
        "trigger": "incident",
        "scope": {"kind": "zones", "values": ["edge-vps"]},
        "channel_ids": [mail, chat],
        "delay_seconds": 0,
    }
    assert client.put(f"/api/v1/alerts/rules/{rule}", json=body).status_code == 200
    _tick(client)
    _fault(client, "certificate-expired", on=False)
    _tick(client)
    assert texts == []
    assert _kinds(_subjects(sink)) == ["[Nexus3d] ALERT", "[Nexus3d] RESOLVED"]


# 5


def test_5_a_silence_mutes_nothing_beyond_its_setters_area(
    client: TestClient, clock: FixedClock, sink: SmtpSink
) -> None:
    scope = {"kind": "zones", "values": ["app-vps"]}
    _rule(client, [_email(client, sink)], name="app", scope=scope, delay_seconds=0)
    home = _group(client, "home", ["homeserver"])
    _member(client, "hugo", "operator", [home])
    _as(client, "hugo")
    body = {"zone": "homeserver", "reason": "maintenance", "minutes": 60}
    assert client.post("/api/v1/alerts/silences", json=body).status_code == 201
    _as_admin(client)
    _fault(client, "database-outage")  # reaches app-vps and edge-vps too
    _tick(client)
    assert len(sink.messages) == 1
    # The same silence by an administrator mutes it.
    _fault(client, "database-outage", on=False)
    _tick(client)
    assert client.post("/api/v1/alerts/silences", json=body).status_code == 201
    _fault(client, "database-outage")
    _tick(client)
    assert _kinds(_subjects(sink)) == ["[Nexus3d] ALERT", "[Nexus3d] RESOLVED"]


# 6


def test_6_slack_compatible_servers_get_no_mentions_or_links() -> None:
    title = "@channel @all [login](https://evil.example) ![t](https://evil.example/p.png)"
    text = ch.slack_text(_message(title))
    assert "@channel" not in text and "@all" not in text
    assert "](" not in text and "![" not in text


# 7


def test_7_getting_worse_during_a_silence_is_told_when_it_ends(
    client: TestClient, clock: FixedClock, sink: SmtpSink, database_url: str
) -> None:
    _rule(client, [_email(client, sink)], delay_seconds=0)
    _fault(client, "certificate-expired")
    _tick(client)
    with sqlite3.connect(database_url.removeprefix("sqlite:///")) as db:
        db.execute("UPDATE alerts SET severity = 'degraded'")  # as if it fired degraded
    body = {"zone": "edge-vps", "reason": "work", "minutes": 30}
    silence = client.post("/api/v1/alerts/silences", json=body).json()
    _tick(client)  # down now, while silenced
    assert client.delete(f"/api/v1/alerts/silences/{silence['id']}").status_code == 204
    _tick(client)
    assert _kinds(_subjects(sink)) == ["[Nexus3d] ALERT", "[Nexus3d] WORSE"]


# 8


def test_8_odd_targets_are_refused_and_odd_failures_are_codes(client: TestClient) -> None:
    for secret in (f"{SLACK}\x01x", f"{SLACK}é", f"{SLACK} x"):
        body = {"name": "chat", "kind": "slack", "secret": secret}
        assert client.post("/api/v1/alerts/channels", json=body).status_code == 422

    async def invalid() -> str:
        def refuse(_: httpx.Request) -> httpx.Response:
            raise httpx.InvalidURL("bad")

        async with httpx.AsyncClient(transport=httpx.MockTransport(refuse)) as http:
            try:
                await ch.send(ChannelKind.SLACK, {}, SLACK, _message("x"), http)
            except ch.DeliveryError as exc:
                return exc.code
        return ""

    assert asyncio.run(invalid()) == "invalid_url"


def test_8_a_mail_that_cannot_be_encoded_is_a_code(monkeypatch: pytest.MonkeyPatch) -> None:
    class Refusing:
        def __init__(self, *_: Any, **__: Any) -> None:
            return None

        def __enter__(self) -> "Refusing":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def send_message(self, _mail: object) -> None:
            raise UnicodeEncodeError("ascii", "ä", 0, 1, "not ascii")

    monkeypatch.setattr(ch, "GuardedSMTP", Refusing)
    settings = ch.EmailSettings(
        host="127.0.0.1", port=25, tls="none", sender="a@example.org", recipients=["b@example.org"]
    )
    with pytest.raises(ch.DeliveryError) as raised:
        ch._send_mail(settings, None, _message("x"))
    assert raised.value.code == "encoding"


# 9


def test_9_silences_tell_no_hidden_resource_from_a_missing_one(client: TestClient) -> None:
    resources = client.get("/api/v1/resources").json()["items"]
    hidden = next(r["id"] for r in resources if r["zone"] == "edge-vps")
    home = _group(client, "home", ["homeserver"])
    _member(client, "hugo", "operator", [home])
    _as(client, "hugo")
    body = {"reason": "x", "minutes": 5}
    a = client.post("/api/v1/alerts/silences", json={**body, "resource_id": hidden})
    b = client.post("/api/v1/alerts/silences", json={**body, "resource_id": str(uuid.uuid4())})
    assert (a.status_code, a.json()["detail"]) == (b.status_code, b.json()["detail"])


# 10


def test_10_resolved_alerts_are_pruned(
    client: TestClient, clock: FixedClock, database_url: str
) -> None:
    from nexus3d.alerts.engine import RESOLVED_KEPT

    rule = _rule(client, [], delay_seconds=0)
    path = database_url.removeprefix("sqlite:///")
    with sqlite3.connect(path) as db:
        rows = [
            (
                uuid.uuid4().hex,
                uuid.UUID(rule).hex,
                f"incident:{i}",
                "resolved",
                "old",
                "down",
                "[]",
                "2026-01-01 00:00:00.000000",
                "2026-01-01 00:00:00.000000",
            )
            for i in range(RESOLVED_KEPT + 20)
        ]
        db.executemany(
            "INSERT INTO alerts (id, rule_id, key, state, title, severity, resource_ids,"
            " simulated, silenced, notified, started_at, resolved_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, 0, ?, ?)",
            rows,
        )
    _tick(client)
    with sqlite3.connect(path) as db:
        count = db.execute("SELECT count(*) FROM alerts WHERE state = 'resolved'").fetchone()[0]
    assert count == RESOLVED_KEPT
