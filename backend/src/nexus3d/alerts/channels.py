"""Notification channels (ADR 0023): what a channel may point at, what a message says,
and how it is sent. Messages carry status and names only; names come from the
infrastructure and are untrusted, so every channel gets plain text with markup and
mentions neutralised."""

import asyncio
import logging
import re
import smtplib
import socket
import ssl
import unicodedata
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx2 as httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator

from nexus3d.alerts.models import ChannelKind, MessageKind
from nexus3d.domain.egress import EgressGuard, EgressRefused
from nexus3d.net import GuardedSMTP, GuardedSMTPSSL

# The HTTP client logs every request URL at INFO; a webhook URL or a Telegram URL is a
# secret (ADR 0023). Only warnings and errors are logged, and those name no URL.
logging.getLogger("httpx2").setLevel(logging.WARNING)

HOST = re.compile(
    r"^(?=.{1,253}$)[A-Za-z0-9]([A-Za-z0-9-]{0,62}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,62}[A-Za-z0-9])?)*$"
)
ADDRESS = re.compile(r"^[^@\s<>\"',;:()\[\]\\]{1,64}@[A-Za-z0-9.-]{1,253}$")
CHAT_ID = re.compile(r"^(-?\d{1,20}|@[A-Za-z][A-Za-z0-9_]{4,31})$")
BOT_TOKEN = re.compile(r"^\d{5,15}:[A-Za-z0-9_-]{30,64}$")
# What people paste instead of the bare token or chat id: the token with the "bot" of
# the API's path, or the whole API address; a public channel's t.me link.
TOKEN_URL = re.compile(r"^(?:https://api\.telegram\.org/)?bot([^/]{1,100})(?:/[A-Za-z]{0,40})?$")
CHANNEL_LINK = re.compile(
    r"^(?:https?://)?(?:www\.)?t(?:elegram)?\.me/([A-Za-z][A-Za-z0-9_]{4,31})/?$"
)
DISCORD_HOSTS = frozenset(
    {"discord.com", "discordapp.com", "ptb.discord.com", "canary.discord.com"}
)
SLACK_HOST = "hooks.slack.com"
TELEGRAM_API = "https://api.telegram.org"
NTFY_HOST = "ntfy.sh"
TOPIC = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
PUSH_TOKEN = re.compile(r"^[A-Za-z0-9._-]{8,128}$")
SUBPATH = re.compile(r"^(/[A-Za-z0-9._~-]+)*/?$")
TIMEOUT_SECONDS = 10.0


class EmailSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    host: str = Field(min_length=1, max_length=253)
    port: int = Field(default=587, ge=1, le=65535)
    tls: Literal["starttls", "tls", "none"] = "starttls"
    sender: str = Field(max_length=320)
    recipients: list[str] = Field(min_length=1, max_length=10)
    username: str | None = Field(default=None, min_length=1, max_length=256)

    @field_validator("host")
    @classmethod
    def _host(cls, host: str) -> str:
        if not HOST.fullmatch(host) and not _ip(host):
            raise ValueError("must be a host name or an IP address, without scheme or port")
        return host

    @field_validator("sender")
    @classmethod
    def _sender(cls, value: str) -> str:
        return _address(value)

    @field_validator("recipients")
    @classmethod
    def _recipients(cls, values: list[str]) -> list[str]:
        return list(dict.fromkeys(_address(v) for v in values))


class TelegramSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    chat_id: str = Field(max_length=40)

    @field_validator("chat_id")
    @classmethod
    def _chat(cls, value: str) -> str:
        value = "".join(value.split())  # "-100 123 456", as some apps show it
        if link := CHANNEL_LINK.fullmatch(value):
            value = f"@{link[1]}"
        if not CHAT_ID.fullmatch(value):
            raise ValueError("must be a numeric chat id (groups start with -) or a @channel name")
        return value


def _ip(text: str) -> bool:
    try:
        socket.inet_pton(socket.AF_INET6 if ":" in text else socket.AF_INET, text)
    except OSError:
        return False
    return True


def _address(value: str) -> str:
    value = value.strip()
    if not ADDRESS.fullmatch(value):
        raise ValueError(f"not an e-mail address: {clean(value, 60)!r}")
    return value


class PushSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=1, max_length=300)


def push_url(kind: ChannelKind, url: str, webhook_hosts: Collection[str] = ()) -> str:
    """The address of an ntfy topic (``https://ntfy.sh/<topic>``) or a Gotify server:
    ntfy.sh over HTTPS, any other host only when the operator allowed it in
    ``NEXUS3D_ALERT_WEBHOOK_HOSTS`` (as for Slack-compatible servers, ADR 0023)."""
    url = url.strip()
    if any(ord(c) <= 0x20 or ord(c) >= 0x7F for c in url):
        raise ValueError("the address must not contain spaces, control or non-ASCII characters")
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.username or parts.password or "@" in parts.netloc:
        raise ValueError("the address must not contain credentials")
    if parts.query or parts.fragment or not host:
        raise ValueError("an address like https://ntfy.sh/your-topic, without ? or #")
    try:
        parts.port  # noqa: B018 - parsing it refuses a port that is not one
    except ValueError:
        raise ValueError("the port must be a number from 1 to 65535") from None
    if parts.port == 0:
        raise ValueError("the port must be a number from 1 to 65535")
    own = parts.netloc.lower() in webhook_hosts or host in webhook_hosts
    public = kind is ChannelKind.NTFY and host == NTFY_HOST and not parts.port
    if not (public and parts.scheme == "https") and not (own and parts.scheme in ("http", "https")):
        raise ValueError(
            ("ntfy.sh over https, or " if kind is ChannelKind.NTFY else "")
            + "a server listed in NEXUS3D_ALERT_WEBHOOK_HOSTS"
        )
    if kind is ChannelKind.NTFY:
        topic = parts.path.removeprefix("/")
        if not TOPIC.fullmatch(topic):
            raise ValueError("an ntfy address ends with its topic: https://ntfy.sh/your-topic")
        return url
    if not SUBPATH.fullmatch(parts.path):
        raise ValueError("a Gotify address is the server, e.g. https://gotify.example")
    return url.rstrip("/")


def check_settings(
    kind: ChannelKind, settings: Mapping[str, Any], webhook_hosts: Collection[str] = ()
) -> dict[str, Any]:
    """The settings of a channel, validated (ValueError otherwise)."""
    if kind is ChannelKind.EMAIL:
        return EmailSettings.model_validate(settings).model_dump()
    if kind is ChannelKind.TELEGRAM:
        return TelegramSettings.model_validate(settings).model_dump()
    if kind in (ChannelKind.NTFY, ChannelKind.GOTIFY):
        given = PushSettings.model_validate(settings)
        return {"url": push_url(kind, given.url, webhook_hosts)}
    if settings:
        raise ValueError(f"a {kind.value} channel has no settings besides its webhook URL")
    return {}


def check_secret(
    kind: ChannelKind,
    secret: str,
    settings: Mapping[str, Any],
    webhook_hosts: Collection[str] = (),
) -> str:
    """The secret of a channel, validated: the webhook URL, the bot token or the SMTP
    password (ValueError otherwise, without repeating the secret)."""
    secret = secret.strip()
    if kind is not ChannelKind.EMAIL and any(ord(c) <= 0x20 or ord(c) >= 0x7F for c in secret):
        raise ValueError("must not contain spaces, control or non-ASCII characters")
    if kind is ChannelKind.EMAIL:
        if not settings.get("username"):
            raise ValueError("a password needs a user name")
        if settings.get("tls") == "none":
            raise ValueError("without TLS no password is sent: choose starttls or tls")
        if not 1 <= len(secret) <= 256:
            raise ValueError("the password must have 1 to 256 characters")
        if any(ord(c) < 0x20 or ord(c) == 0x7F for c in secret):
            raise ValueError("the password must not contain control characters")
        return secret
    if kind in (ChannelKind.NTFY, ChannelKind.GOTIFY):
        if not PUSH_TOKEN.fullmatch(secret):
            raise ValueError("not an access token (8 to 128 letters, digits, . _ -)")
        return secret
    if kind is ChannelKind.TELEGRAM:
        if pasted := TOKEN_URL.fullmatch(secret):
            secret = pasted[1]
        if not BOT_TOKEN.fullmatch(secret):
            raise ValueError("not a Telegram bot token (digits, a colon, then the key)")
        return secret
    parts = urlsplit(secret)
    host = (parts.hostname or "").lower()
    netloc = parts.netloc.lower()
    if parts.username or parts.password or "@" in parts.netloc:
        raise ValueError("the URL must not contain credentials")
    if parts.fragment or len(secret) > 500:
        raise ValueError("not a webhook URL")
    own = netloc in webhook_hosts or host in webhook_hosts
    if kind is ChannelKind.DISCORD:
        if parts.scheme != "https" or host not in DISCORD_HOSTS or parts.port:
            raise ValueError("a Discord webhook URL starts with https://discord.com/api/webhooks/")
        if not parts.path.startswith("/api/webhooks/"):
            raise ValueError("a Discord webhook URL starts with https://discord.com/api/webhooks/")
        return secret
    # Slack, or a Slack-compatible server the operator allowed (Mattermost, Rocket.Chat)
    if own:
        if parts.scheme not in ("http", "https"):
            raise ValueError("the webhook URL must start with http:// or https://")
        return secret
    if parts.scheme != "https" or host != SLACK_HOST or parts.port:
        raise ValueError(
            "a Slack webhook URL starts with https://hooks.slack.com/services/ "
            "(other hosts: NEXUS3D_ALERT_WEBHOOK_HOSTS)"
        )
    if not parts.path.startswith("/services/") or parts.query:
        raise ValueError("a Slack webhook URL starts with https://hooks.slack.com/services/")
    return secret


# --- messages ---

_LABEL = {
    MessageKind.FIRING: "ALERT",
    MessageKind.WORSE: "WORSE",
    MessageKind.REPEAT: "STILL FIRING",
    MessageKind.RESOLVED: "RESOLVED",
    MessageKind.TEST: "TEST",
}


def clean(text: str, limit: int = 200) -> str:
    """Untrusted text as one plain line: no control or format characters (line breaks,
    bidi overrides, zero-width), collapsed spaces, bounded length."""
    kept = "".join(" " if unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") else c for c in text)
    line = " ".join(kept.split())
    return line if len(line) <= limit else line[: limit - 1] + "…"


@dataclass(frozen=True, slots=True)
class Message:
    subject: str
    lines: tuple[str, ...]
    link: str | None = None
    """Into the console; built from the operator's address and an id only."""
    urgent: bool = False
    """Something fails (not a resolved or test message): a higher push priority."""

    @property
    def text(self) -> str:
        return "\n".join((self.subject, *self.lines, *self.link_lines))

    @property
    def link_lines(self) -> tuple[str, ...]:
        return (f"Open: {self.link}",) if self.link else ()


_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_LINKED = {"incident": "incident", "certificate": "resource"}


def link(public_url: str | None, key: str) -> str | None:
    """The console's page of what an alert is about: its incident, the resource of a
    certificate; the settings for a source; None without an address."""
    if not public_url:
        return None
    kind, _, ident = key.partition(":")
    if kind == "source":
        return f"{public_url}/"
    if kind in _LINKED and _ID.fullmatch(ident):
        return f"{public_url}/#/{_LINKED[kind]}/{ident}"
    return None


def compose(
    kind: MessageKind,
    *,
    rule: str,
    title: str,
    status: str,
    zones: list[str] | None,
    since: datetime | None,
    simulated: bool,
    link: str | None = None,
) -> Message:
    subject = f"[Nexus3d] {_LABEL[kind]}: {clean(title, 150)}"
    lines = [f"Rule: {clean(rule, 64)}"]
    if kind is not MessageKind.TEST:
        lines.append(f"Status: {'resolved' if kind is MessageKind.RESOLVED else clean(status, 20)}")
    if zones:
        lines.append(f"Zones: {clean(', '.join(zones), 200)}")
    if since is not None:
        lines.append(f"Since: {since.strftime('%Y-%m-%d %H:%M UTC')}")
    if simulated:
        lines.append("[simulated] A rehearsal or a simulation of the demo, not a real outage.")
    urgent = kind in (MessageKind.FIRING, MessageKind.WORSE, MessageKind.REPEAT)
    return Message(subject=subject, lines=tuple(lines), link=link, urgent=urgent)


_DISCORD_MARKUP = re.compile(r"([\\*_~`|>#\-\[\]()<:])")


def discord_text(message: Message) -> str:
    """Markdown and mention syntax escaped (mentions are also never resolved)."""
    plain = "\n".join((message.subject, *message.lines))
    escaped = _DISCORD_MARKUP.sub(r"\\\1", plain).replace("@", "@​")[:1800]
    # The link is the operator's address and an id: left as is, so it stays a link.
    return "\n".join((escaped, *message.link_lines))


def slack_text(message: Message) -> str:
    """Slack's control characters escaped (no <!channel>, no links); sent as plain text.
    Slack-compatible servers (Mattermost, Rocket.Chat) render Markdown and resolve
    @channel even then: mentions, links and images are broken with a zero-width space."""
    text = message.text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = text.replace("@", "@\u200b").replace("](", "]\u200b(").replace("![", "!\u200b[")
    return text[:3000]


# --- sending ---


class DeliveryError(Exception):
    """Sending failed; ``code`` says how (never the receiver's answer or the secret)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


async def send(
    kind: ChannelKind,
    settings: Mapping[str, Any],
    secret: str | None,
    message: Message,
    http: httpx.AsyncClient,
    guard: EgressGuard | None = None,
) -> None:
    """``guard``: where a channel with an address of its own (mail server, ntfy, Gotify,
    webhooks) may connect; ``http`` must be under the same guard."""
    if kind is ChannelKind.EMAIL:
        mail = EmailSettings.model_validate(settings)
        address = mail.host
        if guard is not None:
            try:
                address = await guard.resolve(mail.host, mail.port)
            except EgressRefused:
                raise DeliveryError("not_allowed") from None
            except OSError:
                raise DeliveryError("connect") from None
        await asyncio.to_thread(_send_mail, mail, secret, message, address)
        return
    if kind is ChannelKind.NTFY:  # a token only for topics with access control
        await _post(http, *ntfy_request(str(settings.get("url", "")), secret, message))
        return
    if not secret:
        raise DeliveryError("no_secret")
    if kind is ChannelKind.DISCORD:
        body: dict[str, Any] = {
            "content": discord_text(message),
            "username": "Nexus3d",
            "allowed_mentions": {"parse": []},
            "flags": 4,  # no link previews
        }
        await _post(http, secret, body)
    elif kind is ChannelKind.SLACK:
        body = {
            "text": slack_text(message),
            "mrkdwn": False,
            "unfurl_links": False,
            "unfurl_media": False,
        }
        await _post(http, secret, body)
    elif kind is ChannelKind.TELEGRAM:
        body = {
            "chat_id": settings.get("chat_id"),
            "text": message.text[:4000],
            "link_preview_options": {"is_disabled": True},
        }
        await _post(http, f"{TELEGRAM_API}/bot{secret}/sendMessage", body, failed=telegram_error)
    elif kind is ChannelKind.GOTIFY:
        await _post(http, *gotify_request(str(settings.get("url", "")), secret, message))


def _body(message: Message) -> str:
    """Plain text: neither ntfy (without its markdown flag) nor Gotify (with text/plain)
    renders markup in it."""
    return "\n".join((*message.lines, *message.link_lines))[:4000]


def ntfy_request(
    url: str, token: str | None, message: Message
) -> tuple[str, dict[str, Any], dict[str, str]]:
    """JSON publishing to the server's root, so names in the title need no header
    encoding; the link opens the console when the notification is tapped."""
    base, _, topic = url.rpartition("/")
    body: dict[str, Any] = {
        "topic": topic,
        "title": clean(message.subject, 250),
        "message": _body(message),
        "priority": 4 if message.urgent else 3,
    }
    if message.link:
        body["click"] = message.link
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return f"{base}/", body, headers


def gotify_request(
    url: str, token: str | None, message: Message
) -> tuple[str, dict[str, Any], dict[str, str]]:
    if not token:
        raise DeliveryError("no_secret")
    extras: dict[str, Any] = {"client::display": {"contentType": "text/plain"}}
    if message.link:
        extras["client::notification"] = {"click": {"url": message.link}}
    body = {
        "title": clean(message.subject, 250),
        "message": _body(message),
        "priority": 8 if message.urgent else 4,
        "extras": extras,
    }
    return f"{url}/message", body, {"X-Gotify-Key": token}


# Telegram says why it refused a message in English; the words are matched to a fixed
# code, and the answer itself is never stored or shown (it is the server's text).
_TELEGRAM_REASONS = (
    ("chat not found", "telegram_chat"),
    ("can't initiate conversation", "telegram_start"),
    ("blocked by the user", "telegram_blocked"),
    ("upgraded to a supergroup", "telegram_supergroup"),
    ("not a member", "telegram_member"),
    ("was kicked", "telegram_member"),
    ("rights", "telegram_rights"),
)


def telegram_error(response: httpx.Response) -> str:
    """A fixed code for a refused Telegram message."""
    if response.status_code in (401, 404):  # 404: the API knows no bot by that token
        return "telegram_token"
    if response.status_code == 429:
        return "rate_limited"
    description = ""
    if len(response.content) <= 4096:
        try:
            answer = response.json()
        except (ValueError, RecursionError):
            answer = None
        if isinstance(answer, dict) and isinstance(answer.get("description"), str):
            description = answer["description"].lower()
    for words, code in _TELEGRAM_REASONS:
        if words in description:
            return code
    return f"http_{response.status_code}"


async def _post(
    http: httpx.AsyncClient,
    url: str,
    body: dict[str, Any],
    headers: dict[str, str] | None = None,
    *,
    failed: Callable[[httpx.Response], str] | None = None,
) -> None:
    try:
        response = await http.post(url, json=body, headers=headers, timeout=TIMEOUT_SECONDS)
    except httpx.TimeoutException:
        raise DeliveryError("timeout") from None
    except httpx.InvalidURL:
        raise DeliveryError("invalid_url") from None
    except httpx.ConnectError as exc:
        if isinstance(exc.__cause__, EgressRefused):
            raise DeliveryError("not_allowed") from None
        raise DeliveryError("connect") from None  # the URL holds the secret: not logged
    except httpx.HTTPError:
        raise DeliveryError("connect") from None
    if not 200 <= response.status_code < 300:
        raise DeliveryError(failed(response) if failed else f"http_{response.status_code}")


def tls_context() -> ssl.SSLContext:
    """Certificates checked against the system's authorities (tests trust their own)."""
    return ssl.create_default_context()


def _send_mail(
    settings: EmailSettings, password: str | None, message: Message, address: str | None = None
) -> None:
    """``address``: the checked address of the mail server to connect to (the name is
    still used for TLS)."""
    address = address or settings.host
    mail = EmailMessage()
    mail["Subject"] = clean(message.subject, 200)
    mail["From"] = settings.sender
    mail["To"] = ", ".join(settings.recipients)
    mail["Date"] = formatdate(localtime=False)
    mail["Message-ID"] = make_msgid(domain="nexus3d.invalid")
    mail.set_content("\n".join((*message.lines, *message.link_lines)) + "\n")
    context = tls_context()
    try:
        if settings.tls == "tls":
            client: smtplib.SMTP = GuardedSMTPSSL(
                address, settings.host, settings.port, TIMEOUT_SECONDS, context
            )
        else:
            client = GuardedSMTP(address, settings.host, settings.port, TIMEOUT_SECONDS)
        with client:
            if settings.tls == "starttls":
                client.starttls(context=context)
            if settings.username and password:
                client.login(settings.username, password)
            client.send_message(mail)
    except UnicodeError:
        raise DeliveryError("encoding") from None
    except smtplib.SMTPAuthenticationError:
        raise DeliveryError("smtp_auth") from None
    except smtplib.SMTPRecipientsRefused:
        raise DeliveryError("smtp_rejected") from None
    except smtplib.SMTPNotSupportedError:
        raise DeliveryError("smtp_no_starttls") from None
    except smtplib.SMTPException:
        raise DeliveryError("smtp") from None
    except ssl.SSLError:
        raise DeliveryError("tls") from None
    except TimeoutError:
        raise DeliveryError("timeout") from None
    except OSError:
        raise DeliveryError("connect") from None
