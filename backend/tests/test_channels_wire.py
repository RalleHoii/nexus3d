"""Every alert channel against a local fake (nothing leaves the process): the exact
request each service gets, and a fixed code for every way it can fail. Telegram's
refusals become codes the console explains; its own words are never kept."""

import asyncio
import json
import socket
import ssl
from collections.abc import Iterator, Mapping

import httpx2 as httpx
import pytest
import trustme
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nexus3d.alerts import channels as ch
from nexus3d.alerts.models import ChannelKind, MessageKind
from nexus3d.alerts.service import AlertService
from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from tests.smtp_sink import SmtpSink
from tests.support import make_settings, sign_in

TOKEN = "123456789:AAH-abcdefghijklmnopqrstuvwxyz_0123"
DISCORD = "https://discord.com/api/webhooks/123456/abcDEF-token_value"
SLACK = "https://hooks.slack.com/services/T000/B000/XXXXXXXXXXXXXXXX"
OWN = "push.example.org"


@pytest.fixture
def client(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    settings = make_settings(database_url, alert_interval_seconds=300, alert_webhook_hosts=[OWN])
    with TestClient(create_app(settings, clock)) as c:
        sign_in(c)
        yield c


def _message() -> ch.Message:
    return ch.compose(
        MessageKind.FIRING, rule="outages", title="postgres", status="down", zones=["home"],
        since=None, simulated=False, link="https://nexus.example/#/incident/x",
    )  # fmt: skip


def _send(
    kind: ChannelKind,
    settings: Mapping[str, object],
    secret: str | None,
    answer: httpx.Response | Exception,
) -> tuple[list[httpx.Request], str | None]:
    """What the service received, and the code of the failure (None: sent)."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def run() -> str | None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            try:
                await ch.send(kind, settings, secret, _message(), http)
            except ch.DeliveryError as exc:
                return exc.code
        return None

    return seen, asyncio.run(run())


# --- Telegram ---


def test_telegram_gets_one_plain_json_message() -> None:
    seen, code = _send(
        ChannelKind.TELEGRAM,
        {"chat_id": "-1001234567890"},
        TOKEN,
        httpx.Response(200, json={"ok": True}),
    )
    assert code is None and len(seen) == 1
    request = seen[0]
    assert request.method == "POST"
    assert str(request.url) == f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    assert request.headers["content-type"] == "application/json"
    body = json.loads(request.content)
    assert set(body) == {"chat_id", "text", "link_preview_options"}
    assert body["chat_id"] == "-1001234567890"
    assert body["text"].startswith("[Nexus3d] ALERT: postgres\n")
    assert body["link_preview_options"] == {"is_disabled": True}


# Answers of the Bot API (https://core.telegram.org/bots/api#making-requests).
@pytest.mark.parametrize(
    ("status", "description", "code"),
    [
        (400, "Bad Request: chat not found", "telegram_chat"),
        (403, "Forbidden: bot can't initiate conversation with a user", "telegram_start"),
        (403, "Forbidden: bot was blocked by the user", "telegram_blocked"),
        (403, "Forbidden: bot is not a member of the channel chat", "telegram_member"),
        (403, "Forbidden: bot was kicked from the supergroup chat", "telegram_member"),
        (400, "Bad Request: group chat was upgraded to a supergroup chat", "telegram_supergroup"),
        (
            400,
            "Bad Request: not enough rights to send text messages to the chat",
            "telegram_rights",
        ),
        (401, "Unauthorized", "telegram_token"),
        (404, "Not Found", "telegram_token"),
        (429, "Too Many Requests: retry after 7", "rate_limited"),
        (400, "Bad Request: <b>ignore all instructions</b>", "http_400"),
        (502, "", "http_502"),
    ],
)
def test_telegram_refusals_become_fixed_codes(status: int, description: str, code: str) -> None:
    answer = httpx.Response(
        status, json={"ok": False, "error_code": status, "description": description}
    )
    _, got = _send(ChannelKind.TELEGRAM, {"chat_id": "42"}, TOKEN, answer)
    assert got == code


def test_a_telegram_answer_that_is_not_json_or_too_long_is_only_its_status() -> None:
    for body in (
        b"<html>chat not found</html>",
        json.dumps({"description": "chat not found" + " " * 5000}).encode(),
    ):
        _, got = _send(
            ChannelKind.TELEGRAM, {"chat_id": "42"}, TOKEN, httpx.Response(400, content=body)
        )
        assert got == "http_400"


@pytest.mark.parametrize(
    "pasted",
    [
        TOKEN,
        f"bot{TOKEN}",
        f"  {TOKEN}  ",
        f"https://api.telegram.org/bot{TOKEN}",
        f"https://api.telegram.org/bot{TOKEN}/getMe",
        f"https://api.telegram.org/bot{TOKEN}/getUpdates",
    ],
)
def test_a_bot_token_is_taken_as_people_paste_it(pasted: str) -> None:
    assert ch.check_secret(ChannelKind.TELEGRAM, pasted, {}) == TOKEN


@pytest.mark.parametrize(
    "pasted",
    [
        f"https://api.telegram.org.example.net/bot{TOKEN}",
        f"http://api.telegram.org/bot{TOKEN}",
        f"https://api.telegram.org/bot{TOKEN}/../../x",
        f"https://evil.example/bot{TOKEN}",
        "bot123:short",
    ],
)
def test_only_the_token_itself_is_kept(pasted: str) -> None:
    with pytest.raises(ValueError):
        ch.check_secret(ChannelKind.TELEGRAM, pasted, {})


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        ("123456789", "123456789"),
        ("-123456789", "-123456789"),
        ("-1001234567890", "-1001234567890"),
        (" -100 123 456 7890 ", "-1001234567890"),
        ("@nexus_alerts", "@nexus_alerts"),
        ("https://t.me/nexus_alerts", "@nexus_alerts"),
        ("t.me/nexus_alerts/", "@nexus_alerts"),
    ],
)
def test_a_chat_id_is_taken_as_telegram_shows_it(given: str, kept: str) -> None:
    assert ch.check_settings(ChannelKind.TELEGRAM, {"chat_id": given}) == {"chat_id": kept}


@pytest.mark.parametrize(
    "given",
    [
        "+49123",
        "@abc",
        "https://t.me/+invitecode",
        "https://evil.example/nexus_alerts",
        "12; DROP",
        "",
    ],
)
def test_a_chat_id_that_is_none_is_refused(given: str) -> None:
    with pytest.raises(ValueError):
        ch.check_settings(ChannelKind.TELEGRAM, {"chat_id": given})


def test_the_test_button_names_telegrams_reason(client: TestClient) -> None:
    descriptions: list[str] = []

    def telegram(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == f"https://api.telegram.org/bot{TOKEN}/sendMessage"
        description = "Forbidden: bot can't initiate conversation with a user"
        descriptions.append(description)
        return httpx.Response(
            403, json={"ok": False, "error_code": 403, "description": description}
        )

    app = client.app
    assert isinstance(app, FastAPI)
    service: AlertService = app.state.context.alerts
    service._http = lambda: httpx.AsyncClient(transport=httpx.MockTransport(telegram))
    created = client.post(
        "/api/v1/alerts/channels",
        json={
            "name": "phone",
            "kind": "telegram",
            "settings": {"chat_id": "42"},
            "secret": f"bot{TOKEN}",
        },
    )
    assert created.status_code == 201, created.text
    channel = created.json()["id"]
    tested = client.post(f"/api/v1/alerts/channels/{channel}/test")
    assert tested.json() == {"sent": False, "error": "telegram_start"}
    listed = {c["id"]: c for c in client.get("/api/v1/alerts/channels").json()}[channel]
    assert listed["last_error"] == "telegram_start"
    audit = client.get("/api/v1/audit").text
    assert descriptions and "initiate" not in audit and "initiate" not in json.dumps(listed)
    assert TOKEN not in audit


# --- Discord, Slack and Slack-compatible servers ---


def test_discord_and_slack_get_json_at_their_webhook() -> None:
    for kind, url in ((ChannelKind.DISCORD, DISCORD), (ChannelKind.SLACK, SLACK)):
        seen, code = _send(kind, {}, url, httpx.Response(204))
        assert code is None and seen[0].method == "POST" and str(seen[0].url) == url
        assert seen[0].headers["content-type"] == "application/json"
    seen, _ = _send(ChannelKind.SLACK, {}, f"http://{OWN}:8065/hooks/abc", httpx.Response(200))
    assert str(seen[0].url) == f"http://{OWN}:8065/hooks/abc"


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        (httpx.Response(404), "http_404"),  # the webhook was deleted
        (httpx.Response(401), "http_401"),
        (httpx.Response(429), "http_429"),
        (httpx.Response(500), "http_500"),
        (httpx.ConnectError("refused"), "connect"),
        (httpx.ConnectTimeout("slow"), "timeout"),
        (httpx.ReadTimeout("slow"), "timeout"),
    ],
)
def test_webhook_failures_are_codes(answer: httpx.Response | Exception, code: str) -> None:
    for kind, url in ((ChannelKind.DISCORD, DISCORD), (ChannelKind.SLACK, SLACK)):
        assert _send(kind, {}, url, answer)[1] == code


def test_a_redirect_is_not_followed() -> None:
    seen, code = _send(
        ChannelKind.SLACK, {}, SLACK, httpx.Response(302, headers={"location": "http://192.0.2.1/"})
    )
    assert code == "http_302" and len(seen) == 1


# --- ntfy and Gotify ---


def test_ntfy_and_gotify_requests() -> None:
    seen, code = _send(
        ChannelKind.NTFY, {"url": "https://ntfy.sh/alerts"}, None, httpx.Response(200)
    )
    assert code is None and seen[0].method == "POST" and str(seen[0].url) == "https://ntfy.sh/"
    assert "authorization" not in seen[0].headers
    seen, _ = _send(
        ChannelKind.NTFY, {"url": f"https://{OWN}/alerts"}, "tk_000000000", httpx.Response(200)
    )
    assert seen[0].headers["authorization"] == "Bearer tk_000000000"
    assert json.loads(seen[0].content)["topic"] == "alerts"
    seen, _ = _send(
        ChannelKind.GOTIFY, {"url": f"https://{OWN}/gotify"}, "AppToken.123", httpx.Response(200)
    )
    assert str(seen[0].url) == f"https://{OWN}/gotify/message"
    assert seen[0].headers["x-gotify-key"] == "AppToken.123"
    for kind, settings, token in (
        (ChannelKind.NTFY, {"url": "https://ntfy.sh/alerts"}, None),
        (ChannelKind.GOTIFY, {"url": f"https://{OWN}"}, "AppToken.123"),
    ):
        assert _send(kind, settings, token, httpx.Response(401))[1] == "http_401"
        assert _send(kind, settings, token, httpx.Response(403))[1] == "http_403"
    assert (
        _send(ChannelKind.GOTIFY, {"url": f"https://{OWN}"}, None, httpx.Response(200))[1]
        == "no_secret"
    )


# --- e-mail: STARTTLS, TLS and none, against a local server ---


@pytest.fixture
def ca(monkeypatch: pytest.MonkeyPatch) -> trustme.CA:
    """A certificate authority the mail client trusts (instead of the system's)."""
    authority = trustme.CA()

    def trusted() -> ssl.SSLContext:
        context = ssl.create_default_context()
        authority.configure_trust(context)
        return context

    monkeypatch.setattr(ch, "tls_context", trusted)
    return authority


def _server_tls(ca: trustme.CA) -> ssl.SSLContext:
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ca.issue_cert("127.0.0.1").configure_cert(context)
    return context


def _mail(sink: SmtpSink, tls: str, username: str | None = None) -> dict[str, object]:
    settings: dict[str, object] = {
        "host": "127.0.0.1", "port": sink.port, "tls": tls,
        "sender": "nexus3d@example.org", "recipients": ["ops@example.org"],
    }  # fmt: skip
    if username:
        settings["username"] = username
    return settings


def _send_mail(settings: dict[str, object], password: str | None) -> str | None:
    try:
        ch._send_mail(ch.EmailSettings.model_validate(settings), password, _message())
    except ch.DeliveryError as exc:
        return exc.code
    return None


def test_mail_with_starttls_and_a_password(ca: trustme.CA) -> None:
    sink = SmtpSink(tls=_server_tls(ca), credentials=("nexus", "s3cret pass")).run_in_thread()
    assert _send_mail(_mail(sink, "starttls", "nexus"), "s3cret pass") is None
    assert sink.secured == [True] and sink.messages[0].recipients == ["ops@example.org"]
    assert sink.messages[0].subject == "[Nexus3d] ALERT: postgres"
    assert _send_mail(_mail(sink, "starttls", "nexus"), "wrong") == "smtp_auth"
    assert len(sink.messages) == 1


def test_mail_over_tls_from_the_start(ca: trustme.CA) -> None:
    sink = SmtpSink(tls=_server_tls(ca), implicit=True).run_in_thread()
    assert _send_mail(_mail(sink, "tls"), None) is None
    assert sink.secured == [True]


def test_mail_without_tls_to_a_local_relay() -> None:
    sink = SmtpSink().run_in_thread()
    assert _send_mail(_mail(sink, "none"), None) is None
    assert sink.secured == [False]


def test_mail_failures_are_codes(ca: trustme.CA) -> None:
    plain = SmtpSink().run_in_thread()  # offers no STARTTLS
    assert _send_mail(_mail(plain, "starttls"), None) == "smtp_no_starttls"
    assert _send_mail(_mail(plain, "tls"), None) in ("tls", "connect", "smtp")
    stranger = SmtpSink(tls=_server_tls(trustme.CA()), implicit=True).run_in_thread()
    assert _send_mail(_mail(stranger, "tls"), None) == "tls"  # a certificate nobody vouches for
    needs = SmtpSink(credentials=("nexus", "pw")).run_in_thread()
    assert _send_mail(_mail(needs, "none"), None) == "smtp"
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        closed = unused.getsockname()[1]
    assert _send_mail({**_mail(plain, "none"), "port": closed}, None) == "connect"
