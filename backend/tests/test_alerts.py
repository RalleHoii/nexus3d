"""Alerts (ADR 0023): rules, delay, repeats, silences, channels and their secrets."""

import json
import re
import sqlite3
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import httpx2 as httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nexus3d.alerts import channels as ch
from nexus3d.alerts.models import ChannelKind, MessageKind
from nexus3d.alerts.service import AlertService
from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from nexus3d.vault import new_key
from tests.smtp_sink import SmtpSink
from tests.support import make_settings, sign_in
from tests.test_access import _as, _as_admin, _group, _member

DISCORD = "https://discord.com/api/webhooks/123456/abcDEF-token_value"
SLACK = "https://hooks.slack.com/services/T000/B000/XXXXXXXXXXXXXXXX"
TOKEN = "123456789:AAH-abcdefghijklmnopqrstuvwxyz_0123"


@pytest.fixture
def sink() -> SmtpSink:
    return SmtpSink().run_in_thread()


@pytest.fixture
def client(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    settings = make_settings(database_url, alert_interval_seconds=300)
    with TestClient(create_app(settings, clock)) as c:
        sign_in(c)
        yield c


def _service(client: TestClient) -> AlertService:
    app = client.app
    assert isinstance(app, FastAPI)
    service: AlertService = app.state.context.alerts
    return service


def _tick(client: TestClient) -> None:
    portal = client.portal
    assert portal is not None
    portal.call(_service(client).tick)


def _later(clock: FixedClock, seconds: float) -> None:
    clock.set(clock.now() + timedelta(seconds=seconds))


def _email(client: TestClient, sink: SmtpSink, name: str = "mail") -> str:
    body = {
        "name": name,
        "kind": "email",
        "settings": {
            "host": "127.0.0.1",
            "port": sink.port,
            "tls": "none",
            "sender": "nexus3d@example.org",
            "recipients": ["ops@example.org"],
        },
    }
    response = client.post("/api/v1/alerts/channels", json=body)
    assert response.status_code == 201, response.text
    channel_id: str = response.json()["id"]
    return channel_id


def _rule(client: TestClient, channels: list[str], **overrides: Any) -> str:
    body = {
        "name": "outages",
        "trigger": "incident",
        "scope": {"kind": "zones", "values": ["edge-vps"]},
        "channel_ids": channels,
        "delay_seconds": 120,
        **overrides,
    }
    response = client.post("/api/v1/alerts/rules", json=body)
    assert response.status_code == 201, response.text
    rule_id: str = response.json()["id"]
    return rule_id


def _fault(client: TestClient, name: str, on: bool = True) -> None:
    method = client.put if on else client.delete
    assert method(f"/api/v1/simulation/faults/{name}").status_code == 200


def _subjects(sink: SmtpSink) -> list[str]:
    return [m.subject for m in sink.messages]


# --- what a channel may point at ---


@pytest.mark.parametrize(
    ("kind", "secret", "ok"),
    [
        (ChannelKind.DISCORD, DISCORD, True),
        (ChannelKind.DISCORD, "https://discord.com.example.net/api/webhooks/1/x", False),
        (ChannelKind.DISCORD, "http://discord.com/api/webhooks/1/x", False),
        (ChannelKind.DISCORD, "https://user:pw@discord.com/api/webhooks/1/x", False),
        (ChannelKind.DISCORD, "https://discord.com:8443/api/webhooks/1/x", False),
        (ChannelKind.DISCORD, "https://discord.com/oauth2/authorize", False),
        (ChannelKind.SLACK, SLACK, True),
        (ChannelKind.SLACK, "https://hooks.slack.com.example.net/services/x", False),
        (ChannelKind.SLACK, "https://192.0.2.10/services/x", False),
        (ChannelKind.SLACK, "file:///etc/passwd", False),
        (ChannelKind.TELEGRAM, TOKEN, True),
        (ChannelKind.TELEGRAM, "not-a-token", False),
        (ChannelKind.TELEGRAM, "123:../../evil", False),
    ],
)
def test_webhooks_go_only_to_their_service(kind: ChannelKind, secret: str, ok: bool) -> None:
    if ok:
        assert ch.check_secret(kind, secret, {}) == secret
    else:
        with pytest.raises(ValueError, match=r"^(?!.*" + "token_value" + ")"):
            ch.check_secret(kind, secret, {})


def test_a_slack_compatible_server_needs_the_operators_permission() -> None:
    url = "http://chat.example.org:8065/hooks/abc"
    with pytest.raises(ValueError):
        ch.check_secret(ChannelKind.SLACK, url, {})
    assert ch.check_secret(ChannelKind.SLACK, url, {}, {"chat.example.org:8065"}) == url
    with pytest.raises(ValueError):
        ch.check_secret(
            ChannelKind.SLACK, "http://u:p@chat.example.org:8065/x", {}, {"chat.example.org:8065"}
        )


def test_mail_settings_and_no_password_without_tls() -> None:
    settings = ch.check_settings(
        ChannelKind.EMAIL,
        {"host": "mail.example.org", "sender": "a@example.org", "recipients": ["b@example.org"]},
    )
    assert settings["tls"] == "starttls" and settings["port"] == 587
    with pytest.raises(ValueError):
        ch.check_settings(ChannelKind.EMAIL, {**settings, "host": "smtp://mail.example.org"})
    with pytest.raises(ValueError):
        ch.check_settings(
            ChannelKind.EMAIL, {**settings, "recipients": ["b@example.org\r\nBcc: x@example.org"]}
        )
    with pytest.raises(ValueError, match="needs a user name"):
        ch.check_secret(ChannelKind.EMAIL, "pw", settings)
    plain = {**settings, "tls": "none", "username": "nexus"}
    with pytest.raises(ValueError, match="without TLS"):
        ch.check_secret(ChannelKind.EMAIL, "pw", plain)
    with pytest.raises(ValueError):
        ch.check_settings(ChannelKind.TELEGRAM, {"chat_id": "12; DROP"})


# --- what a message says ---


def _message(title: str) -> ch.Message:
    return ch.compose(
        MessageKind.FIRING,
        rule="outages",
        title=title,
        status="down",
        zones=["edge-vps"],
        since=None,
        simulated=True,
    )


def test_names_are_one_plain_line() -> None:
    message = _message("evil\r\nBcc: x@example.org‮​ name")
    assert "\r" not in message.text.split("\n")[0] and "Bcc" in message.subject
    assert "‮" not in message.text and "​" not in message.text
    assert message.subject == "[Nexus3d] ALERT: evil Bcc: x@example.org name"
    assert message.lines[-1].startswith("[simulated]")


def test_discord_and_slack_mention_and_link_nobody() -> None:
    message = _message("@everyone <@123> [click](https://evil.example) **bold**")
    discord = ch.discord_text(message)
    assert "@everyone" not in discord and "@\u200beveryone" in discord
    assert re.search(r"(?<!\\)[<\[\]()*]", discord) is None  # all markup escaped
    assert "\\*\\*bold\\*\\*" in discord
    slack = ch.slack_text(_message("<!channel> <https://evil.example|click> & co"))
    assert "<!channel>" not in slack and "<https" not in slack and "&amp; co" in slack


def test_each_service_gets_plain_text_without_mentions() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(204)

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            message = _message("@here postgres")
            await ch.send(ChannelKind.DISCORD, {}, DISCORD, message, http)
            await ch.send(ChannelKind.SLACK, {}, SLACK, message, http)
            await ch.send(ChannelKind.TELEGRAM, {"chat_id": "-100123"}, TOKEN, message, http)

    import asyncio

    asyncio.run(run())
    discord, slack, telegram = (json.loads(r.content) for r in seen)
    assert discord["allowed_mentions"] == {"parse": []} and discord["flags"] == 4
    assert slack["mrkdwn"] is False and slack["unfurl_links"] is False
    assert "parse_mode" not in telegram and telegram["chat_id"] == "-100123"
    assert str(seen[2].url) == f"https://api.telegram.org/bot{TOKEN}/sendMessage"


def test_names_with_markup_reach_every_channel_as_text(monkeypatch: pytest.MonkeyPatch) -> None:
    """Finding 10 of 2026-11-05: < > " & in a name are never markup in a notification."""
    name = '<b onclick="x">db</b> & <https://evil.example|click>'
    message = _message(name)
    seen: list[httpx.Request] = []
    mails: list[Any] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    class Mailbox:
        def __init__(self, *_: Any) -> None:
            return None

        def __enter__(self) -> "Mailbox":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def send_message(self, mail: Any) -> None:
            mails.append(mail)

    monkeypatch.setattr(ch, "GuardedSMTP", Mailbox)

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            await ch.send(ChannelKind.DISCORD, {}, DISCORD, message, http)
            await ch.send(ChannelKind.SLACK, {}, SLACK, message, http)
            await ch.send(ChannelKind.TELEGRAM, {"chat_id": "-100123"}, TOKEN, message, http)
            await ch.send(
                ChannelKind.NTFY, {"url": "https://ntfy.example/alerts"}, None, message, http
            )
            await ch.send(ChannelKind.GOTIFY, {"url": "https://gotify.example"}, "t", message, http)
            mail = {"host": "192.0.2.25", "port": 25, "tls": "none"}
            mail |= {"sender": "a@example.org", "recipients": ["b@example.org"]}
            await ch.send(ChannelKind.EMAIL, mail, None, message, http)

    import asyncio

    asyncio.run(run())
    discord, slack, telegram, ntfy, gotify = (json.loads(r.content) for r in seen)
    assert re.search(r"(?<!\\)[<>\[\]()]", discord["content"]) is None
    assert (
        "<b" not in slack["text"] and "&lt;b onclick" in slack["text"] and slack["mrkdwn"] is False
    )
    assert "parse_mode" not in telegram and name in telegram["text"]
    assert "markdown" not in ntfy and name in ntfy["title"]
    assert gotify["extras"]["client::display"] == {"contentType": "text/plain"}
    (mail,) = mails
    assert mail.get_content_type() == "text/plain" and name in mail["Subject"]


def test_failures_are_codes_without_the_secret() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}")

    async def run() -> str:
        async with httpx.AsyncClient(transport=httpx.MockTransport(refuse)) as http:
            try:
                await ch.send(ChannelKind.TELEGRAM, {"chat_id": "1"}, TOKEN, _message("x"), http)
            except ch.DeliveryError as exc:
                return f"{exc.code} {exc}"
        return ""

    import asyncio

    text = asyncio.run(run())
    assert text == "connect connect" and TOKEN not in text


# --- one message per outage, and one when it is over ---


def test_an_outage_sends_one_message_and_its_end_one(
    client: TestClient, clock: FixedClock, sink: SmtpSink
) -> None:
    _rule(client, [_email(client, sink)])
    _fault(client, "certificate-expired")
    _tick(client)
    alerts = client.get("/api/v1/alerts").json()
    assert [a["state"] for a in alerts] == ["pending"]
    assert sink.messages == []
    _later(clock, 121)
    _tick(client)
    _tick(client)
    assert len(sink.messages) == 1
    mail = sink.messages[0]
    assert mail.subject.startswith("[Nexus3d] ALERT: ") and "cert" in mail.subject.lower()
    assert "Zones: edge-vps" in mail.body and "[simulated]" in mail.body
    assert mail.recipients == ["ops@example.org"]
    _fault(client, "certificate-expired", on=False)
    _tick(client)
    _tick(client)
    assert len(sink.messages) == 2 and sink.messages[1].subject.startswith("[Nexus3d] RESOLVED: ")
    history = client.get("/api/v1/alerts", params={"state": "resolved"}).json()
    assert [d["state"] for d in history[0]["deliveries"]] == ["sent", "sent"]


def test_open_consoles_hear_when_an_alert_opens_fires_and_ends(
    client: TestClient, clock: FixedClock, sink: SmtpSink
) -> None:
    """The bell fetched the alerts on the incident's events, before the alert existed,
    and then waited for its next poll (up to a minute; CI run 34 of 2026-12-18)."""
    calls: list[int] = []
    _service(client)._on_change = lambda: calls.append(1)
    _rule(client, [_email(client, sink)])
    _tick(client)
    assert calls == []
    _fault(client, "certificate-expired")
    _tick(client)
    opened = len(calls)
    assert opened >= 1
    _tick(client)
    assert len(calls) == opened  # nothing changed, nothing said
    _later(clock, 130)
    _tick(client)
    fired = len(calls)
    assert fired > opened
    _fault(client, "certificate-expired", on=False)
    _tick(client)
    assert len(calls) > fired


def test_a_flap_shorter_than_the_delay_sends_nothing(
    client: TestClient, clock: FixedClock, sink: SmtpSink
) -> None:
    _rule(client, [_email(client, sink)])
    _fault(client, "certificate-expired")
    _tick(client)
    _later(clock, 60)
    _fault(client, "certificate-expired", on=False)
    _tick(client)
    _later(clock, 120)
    _tick(client)
    assert sink.messages == []
    assert client.get("/api/v1/alerts", params={"state": "all"}).json() == []


def test_out_of_scope_incidents_send_nothing(
    client: TestClient, clock: FixedClock, sink: SmtpSink
) -> None:
    _rule(client, [_email(client, sink)], scope={"kind": "zones", "values": ["app-vps"]})
    _fault(client, "certificate-expired")
    _later(clock, 200)
    _tick(client)
    assert sink.messages == []


def test_repeats_until_acknowledged(client: TestClient, clock: FixedClock, sink: SmtpSink) -> None:
    _rule(client, [_email(client, sink)], delay_seconds=0, repeat_minutes=30)
    _fault(client, "certificate-expired")
    _tick(client)
    _later(clock, 30 * 60)
    _tick(client)
    assert [s.split(":")[0] for s in _subjects(sink)] == [
        "[Nexus3d] ALERT",
        "[Nexus3d] STILL FIRING",
    ]
    alert = client.get("/api/v1/alerts").json()[0]
    acked = client.post(f"/api/v1/alerts/{alert['id']}/acknowledge")
    assert acked.status_code == 200 and acked.json()["acknowledged_by"] == "admin"
    _later(clock, 30 * 60)
    _tick(client)
    assert len(sink.messages) == 2


def test_a_silence_holds_the_message_until_it_ends(
    client: TestClient, clock: FixedClock, sink: SmtpSink
) -> None:
    _rule(client, [_email(client, sink)], delay_seconds=0)
    body = {"zone": "edge-vps", "reason": "certificate renewal", "minutes": 30}
    silence = client.post("/api/v1/alerts/silences", json=body)
    assert silence.status_code == 201, silence.text
    _fault(client, "certificate-expired")
    _tick(client)
    alert = client.get("/api/v1/alerts").json()[0]
    assert alert["state"] == "firing" and alert["silenced"] is True
    assert sink.messages == []
    _later(clock, 31 * 60)
    _tick(client)
    assert len(sink.messages) == 1
    audit = client.get("/api/v1/audit").json()["items"]
    assert any("silenced zone edge-vps" in (e["detail"] or "") for e in audit)


def test_a_disabled_rule_resolves_its_alerts_quietly(
    client: TestClient, clock: FixedClock, sink: SmtpSink
) -> None:
    rule = _rule(client, [channel := _email(client, sink)], delay_seconds=0)
    _fault(client, "certificate-expired")
    _tick(client)
    assert len(sink.messages) == 1
    body = {
        "name": "outages",
        "trigger": "incident",
        "enabled": False,
        "scope": {"kind": "zones", "values": ["edge-vps"]},
        "channel_ids": [channel],
    }
    assert client.put(f"/api/v1/alerts/rules/{rule}", json=body).status_code == 200
    _tick(client)
    assert len(sink.messages) == 1
    assert client.get("/api/v1/alerts").json() == []


def test_certificate_and_source_rules(
    client: TestClient, clock: FixedClock, sink: SmtpSink
) -> None:
    channel = _email(client, sink)
    _rule(
        client,
        [channel],
        name="certs",
        trigger="certificate",
        scope={"kind": "all"},
        delay_seconds=0,
    )
    _fault(client, "certificate-expired")
    _tick(client)
    assert any("has expired" in s for s in _subjects(sink))
    refused = client.post(
        "/api/v1/alerts/rules",
        json={"name": "src", "trigger": "source", "scope": {"kind": "zones", "values": ["a"]}},
    )
    assert refused.status_code == 422


# --- failures and retries ---


def test_a_failed_delivery_is_tried_three_times(client: TestClient, clock: FixedClock) -> None:
    body = {
        "name": "mail",
        "kind": "email",
        "settings": {
            "host": "127.0.0.1",
            "port": 9,  # discard: nothing listens
            "tls": "none",
            "sender": "nexus3d@example.org",
            "recipients": ["ops@example.org"],
        },
    }
    channel = client.post("/api/v1/alerts/channels", json=body).json()["id"]
    _rule(client, [channel], delay_seconds=0)
    _fault(client, "certificate-expired")
    for wait in (0, 30, 60):
        _later(clock, wait)
        _tick(client)
    alert = client.get("/api/v1/alerts").json()[0]
    assert [(d["state"], d["error"]) for d in alert["deliveries"]] == [("failed", "connect")]
    channels = client.get("/api/v1/alerts/channels").json()
    assert channels[0]["last_state"] == "failed" and channels[0]["last_error"] == "connect"


def test_a_test_message_reports_whether_it_went_out(client: TestClient, sink: SmtpSink) -> None:
    channel = _email(client, sink)
    result = client.post(f"/api/v1/alerts/channels/{channel}/test").json()
    assert result == {"sent": True, "error": None}
    assert sink.messages[0].subject == "[Nexus3d] TEST: Nexus3d can reach this channel"


# --- secrets ---


def test_channel_secrets_are_write_only_and_sealed(client: TestClient, database_url: str) -> None:
    body = {"name": "chat", "kind": "discord", "secret": DISCORD}
    created = client.post("/api/v1/alerts/channels", json=body)
    assert created.status_code == 201, created.text
    assert created.json()["secret_set"] is True
    listed = client.get("/api/v1/alerts/channels").text
    assert "token_value" not in listed and "webhooks" not in listed
    path = database_url.removeprefix("sqlite:///")
    with sqlite3.connect(path) as db:
        stored = db.execute("SELECT secret FROM alert_channels").fetchone()[0]
    assert stored.startswith("enc:v1:") and "token_value" not in stored
    audit = client.get("/api/v1/audit").text
    assert "token_value" not in audit
    # A change without a secret keeps it; a webhook channel cannot lose it.
    channel = created.json()["id"]
    keep = client.put(
        f"/api/v1/alerts/channels/{channel}", json={"name": "chat2", "kind": "discord"}
    )
    assert keep.status_code == 200 and keep.json()["secret_set"] is True
    empty = {"name": "chat2", "kind": "discord", "secret": ""}
    assert client.put(f"/api/v1/alerts/channels/{channel}", json=empty).status_code == 422
    other = {"name": "chat2", "kind": "slack"}
    assert client.put(f"/api/v1/alerts/channels/{channel}", json=other).status_code == 409


def test_a_webhook_channel_needs_its_url(client: TestClient) -> None:
    response = client.post("/api/v1/alerts/channels", json={"name": "chat", "kind": "slack"})
    assert response.status_code == 422


def test_channel_secrets_are_sealed_again_when_the_key_rotates(
    database_url: str, clock: FixedClock
) -> None:
    first, second = new_key(), new_key()
    path = database_url.removeprefix("sqlite:///")

    def stored() -> str:
        with sqlite3.connect(path) as db:
            value: str = db.execute("SELECT secret FROM alert_channels").fetchone()[0]
        return value

    with TestClient(create_app(make_settings(database_url, secret_key=first), clock)) as c:
        sign_in(c)
        c.post(
            "/api/v1/alerts/channels", json={"name": "chat", "kind": "discord", "secret": DISCORD}
        )
    before = stored()
    with TestClient(
        create_app(make_settings(database_url, secret_key=second, secret_key_old=first), clock)
    ):
        pass
    assert stored() != before and stored().startswith("enc:v1:")


# --- who sees and does what ---


def test_alerts_are_shown_in_the_users_area(
    client: TestClient, clock: FixedClock, sink: SmtpSink
) -> None:
    _rule(client, [_email(client, sink)], delay_seconds=0)
    _fault(client, "certificate-expired")
    _tick(client)
    edge = _group(client, "edge", ["edge-vps"])
    home = _group(client, "home", ["homeserver"])
    _member(client, "eddie", "viewer", [edge])
    _member(client, "hugo", "operator", [home])
    _as(client, "eddie")
    alerts = client.get("/api/v1/alerts").json()
    assert len(alerts) == 1 and alerts[0]["deliveries"] == []
    assert client.post(f"/api/v1/alerts/{alerts[0]['id']}/acknowledge").status_code == 403
    _as(client, "hugo")
    assert client.get("/api/v1/alerts").json() == []
    assert client.post(f"/api/v1/alerts/{alerts[0]['id']}/acknowledge").status_code == 404
    outside = {"zone": "edge-vps", "reason": "x", "minutes": 5}
    assert client.post("/api/v1/alerts/silences", json=outside).status_code == 403
    inside = {"zone": "homeserver", "reason": "x", "minutes": 5}
    assert client.post("/api/v1/alerts/silences", json=inside).status_code == 201
    assert client.get("/api/v1/alerts/channels").status_code == 403
    _as_admin(client)
    assert len(client.get("/api/v1/alerts/silences").json()) == 1


def test_a_silence_lasts_at_most_seven_days(client: TestClient) -> None:
    body = {"zone": "homeserver", "reason": "x", "minutes": 7 * 24 * 60 + 1}
    assert client.post("/api/v1/alerts/silences", json=body).status_code == 422
    both = {
        "zone": "homeserver",
        "resource_id": "00000000-0000-0000-0000-000000000001",
        "reason": "x",
        "minutes": 5,
    }
    assert client.post("/api/v1/alerts/silences", json=both).status_code == 422


def test_an_incident_that_gets_worse_sends_one_more_message(
    client: TestClient, clock: FixedClock, sink: SmtpSink, database_url: str
) -> None:
    _rule(client, [_email(client, sink)], delay_seconds=0)
    _fault(client, "certificate-expired")
    _tick(client)
    # As if it had fired while degraded: the incident is down now.
    path = database_url.removeprefix("sqlite:///")
    with sqlite3.connect(path) as db:
        db.execute("UPDATE alerts SET severity = 'degraded'")
    _tick(client)
    _tick(client)
    assert [s.split(":")[0] for s in _subjects(sink)] == ["[Nexus3d] ALERT", "[Nexus3d] WORSE"]


def test_no_resolved_message_when_none_was_wanted_or_nothing_was_sent(
    client: TestClient, clock: FixedClock, sink: SmtpSink
) -> None:
    channel = _email(client, sink)
    _rule(client, [channel], delay_seconds=0, notify_resolved=False)
    _rule(client, [channel], name="silenced", delay_seconds=0)
    silence = {"zone": "edge-vps", "reason": "work", "minutes": 30}
    _fault(client, "certificate-expired")
    _tick(client)
    assert len(sink.messages) == 2  # one per rule
    client.post("/api/v1/alerts/silences", json=silence)
    _fault(client, "certificate-expired", on=False)
    _fault(client, "certificate-expired")
    _tick(client)  # the second rule's new alert fires silenced: nothing is sent
    _fault(client, "certificate-expired", on=False)
    _tick(client)
    _tick(client)
    subjects = [s.split(":")[0] for s in _subjects(sink)]
    assert subjects.count("[Nexus3d] RESOLVED") == 1  # the second rule's first alert only


def test_a_message_links_to_the_console_when_its_address_is_set(
    database_url: str, clock: FixedClock, sink: SmtpSink
) -> None:
    """Product review: a message said what fails, but not where to look."""
    settings = make_settings(
        database_url, alert_interval_seconds=300, public_url="https://nexus.example/"
    )
    with TestClient(create_app(settings, clock)) as client:
        sign_in(client)
        _rule(client, [_email(client, sink)], delay_seconds=0)
        _fault(client, "certificate-expired")
        _tick(client)
        _tick(client)
        alert = client.get("/api/v1/alerts").json()[0]
    assert len(sink.messages) == 1
    links = re.findall(r"Open: (\S+)", sink.messages[0].body)
    assert len(links) == 1
    assert alert["incident_id"] is not None
    assert links == [f"https://nexus.example/#/incident/{alert['incident_id']}"]


def test_links_are_built_from_the_address_and_an_id_only() -> None:
    ident = "01a172b1-3f56-70ca-b327-c993632a9d99"
    assert ch.link(None, f"incident:{ident}") is None
    assert ch.link("https://nexus.example", f"incident:{ident}") == (
        f"https://nexus.example/#/incident/{ident}"
    )
    assert ch.link("https://nexus.example", f"certificate:{ident}") == (
        f"https://nexus.example/#/resource/{ident}"
    )
    assert ch.link("https://nexus.example", "source:x") == "https://nexus.example/"
    assert ch.link("https://nexus.example", "incident:../../evil") is None
    message = ch.compose(
        MessageKind.FIRING, rule="r", title="t_[x](y)", status="down", zones=None,
        since=None, simulated=False, link=f"https://nexus.example/#/incident/{ident}",
    )  # fmt: skip
    discord = ch.discord_text(message)
    assert discord.endswith(f"\nOpen: https://nexus.example/#/incident/{ident}")
    assert "t\\_\\[x\\]\\(y\\)" in discord  # the rest still escaped


@pytest.mark.parametrize(
    "url",
    ["ftp://nexus.example", "https://user:pw@nexus.example", "https://nexus.example/?a=1",
     "https://nexus.example/#x", "nexus.example", "https://nexus.example/a b"],
)  # fmt: skip
def test_the_console_address_is_checked(url: str) -> None:
    with pytest.raises(ValueError, match="NEXUS3D_PUBLIC_URL"):
        make_settings("sqlite://", public_url=url)
