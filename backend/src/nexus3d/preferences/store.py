"""Load and save console settings. The AI provider's API key is stored on its own row:
it is written, used by the backend and never read back out through the API (ADR 0015)."""

import hashlib
import json
import logging
import threading
from datetime import datetime
from pathlib import PurePosixPath
from typing import Any, Literal, Self
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus3d.config import (
    MAX_SCENARIOS,
    MAX_ZONES,
    RESERVED_SOURCE_NAMES,
    ExportedBackup,
    Notes,
    ProxmoxSourceConfig,
    ScenarioConfig,
    SourceConfig,
    Theme,
    ZoneConfig,
    check_declared,
    check_scenarios,
    check_zones,
)
from nexus3d.domain.addresses import console_address
from nexus3d.domain.egress import parse_networks
from nexus3d.llm.openai_compatible import ZDR_HOSTS, validate_base_url
from nexus3d.preferences.models import SettingRow
from nexus3d.vault import Vault

log = logging.getLogger(__name__)

PREFERENCES = "preferences"
ASSISTANT_KEY = "assistant_api_key"
UNREADABLE = "preferences_unreadable"
"""The stored settings as they were when they first could not be read in full: kept for
recovery instead of being overwritten by the first change."""

WRITES = threading.Lock()
"""Held around every read-modify-write of the settings, so changes made at the same
time do not undo each other (one process, ADR 0003)."""

Provider = Literal["none", "anthropic", "openai-compatible"]
Effort = Literal["low", "medium", "high", "xhigh", "max"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AssistantPreference(_Strict):
    provider: Provider = "none"
    model: str | None = Field(default=None, min_length=1, max_length=200)
    base_url: str | None = Field(default=None, max_length=500)
    """``openai-compatible`` only."""
    effort: Effort = "high"
    """``anthropic`` only."""
    preset: str | None = Field(default=None, pattern=r"^[a-z0-9-]{1,40}$")
    """Which preset of the console the settings came from (e.g. ``openrouter``); for
    display only, the provider, address and model decide what happens (ADR 0019)."""
    require_zdr: bool = False
    """OpenRouter only: route requests only to endpoints without data retention."""

    @field_validator("base_url")
    @classmethod
    def _base_url(cls, url: str | None) -> str | None:
        return None if url is None else validate_base_url(url)

    @model_validator(mode="after")
    def _complete(self) -> Self:
        if self.provider == "openai-compatible" and not (self.base_url and self.model):
            raise ValueError("an OpenAI-compatible server needs a base URL and a model")
        if self.require_zdr and (
            self.provider != "openai-compatible"
            or urlsplit(self.base_url or "").hostname not in ZDR_HOSTS
        ):
            raise ValueError("zero data retention can only be required from OpenRouter")
        return self


class EgressPreference(_Strict):
    """Where checks, alert channels and the AI may connect besides the internet (finding
    1 of 2026-11-05); administrators only. Some addresses are never allowed
    (``nexus3d.domain.egress``)."""

    lan: bool = True
    """Private networks (RFC 1918, ULA, shared address space)."""
    loopback: bool = False
    """The machine Nexus3d runs on (never Nexus3d's own port)."""
    networks: list[str] = Field(default_factory=list, max_length=50)
    """If any, only these private networks (``192.168.1.0/24``)."""

    @field_validator("networks")
    @classmethod
    def _networks(cls, values: list[str]) -> list[str]:
        return [str(n) for n in parse_networks(values)]


class BackupPreference(ExportedBackup):
    """Automatic copies of the database (phase 2 plan §9.2), set in the console."""

    directory: str | None = Field(default=None, max_length=500)
    """An absolute folder; None: ``backups/`` next to the database."""

    @field_validator("directory")
    @classmethod
    def _directory(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        path = PurePosixPath(value.strip())
        if not path.is_absolute() or ".." in path.parts or "\x00" in value:
            raise ValueError("must be an absolute folder, e.g. /data/backups")
        if str(path) == "/":
            raise ValueError("choose a folder, not the root")
        return str(path)


class Preferences(_Strict):
    demo: bool | None = None
    """None: the default of the installation (on)."""
    sources: list[SourceConfig] = Field(default_factory=list, max_length=50)
    zones: list[ZoneConfig] = Field(default_factory=list, max_length=MAX_ZONES)
    """Zones declared as objects (ADR 0017): colour, description, parent."""
    scenarios: list[ScenarioConfig] = Field(default_factory=list, max_length=MAX_SCENARIOS)
    """Rehearsals of failures on the own inventory (ADR 0028)."""
    assistant: AssistantPreference = Field(default_factory=AssistantPreference)
    behind_proxy: bool = False
    """Trust forwarded headers from reverse proxies on private networks."""
    require_2fa_admins: bool = False
    """Administrators must set up a second factor before anything else (ADR 0021)."""
    backup: BackupPreference = Field(default_factory=BackupPreference)
    egress: EgressPreference = Field(default_factory=EgressPreference)
    ai_enabled: bool = True
    """Off: no AI anywhere in the console; the assistant's settings stay (ADR 0026)."""
    assistant_notes: Notes | None = None
    """The administrators' own instructions for the assistant (conventions, context),
    after the standing ones (``nexus3d.guide``)."""
    theme_default: Theme | None = None
    """The installation's theme for accounts without their own (ADR 0018); None: Neon
    night (a light system preference only suggests a light theme)."""
    update_check: bool = False
    """Ask GitHub once a day whether a newer release exists (ADR 0032); opt-in."""
    onboarding_done: bool = False
    agent_url: str | None = Field(default=None, max_length=300)
    """The address servers reach the console at, for the agent's command (another
    network: a Tailscale name or a gateway); None: the address the page is open at."""

    @field_validator("agent_url")
    @classmethod
    def _agent_url(cls, value: str | None) -> str | None:
        return None if value is None else console_address(value)

    @model_validator(mode="after")
    def _names(self) -> Self:
        names = [s.name for s in self.sources]
        if len(names) != len(set(names)):
            raise ValueError("source names must be unique")
        if reserved := RESERVED_SOURCE_NAMES & set(names):
            raise ValueError(f"source names reserved for the demo: {sorted(reserved)}")
        check_declared(self.sources)
        check_zones(self.zones)
        check_scenarios(self.scenarios)
        return self


def revision(preferences: Preferences) -> str:
    """Changes with every change of the settings: a save based on an older state can be
    refused instead of undoing what changed in between."""
    return hashlib.sha256(preferences.model_dump_json().encode()).hexdigest()[:16]


def load(session: Session) -> Preferences:
    row = session.get(SettingRow, PREFERENCES)
    if row is None:
        return Preferences()
    try:
        return Preferences.model_validate_json(row.value)
    except ValidationError as exc:
        # E.g. stored by another version: keep what is still valid instead of failing
        # the start, which the console could then not repair.
        log.warning("stored console settings are partly invalid, using the rest: %s", exc)
        return _salvage(row.value)


_SOURCE = TypeAdapter(SourceConfig)


def _number(text: str) -> int | str:
    # Python refuses to convert integers of more than 4300 digits; such a value only
    # invalidates its source instead of the whole row.
    return int(text) if len(text) <= 30 else text


def _salvage(raw: str) -> Preferences:
    try:
        data: Any = json.loads(raw, parse_int=_number)
    except ValueError:
        return Preferences()
    if not isinstance(data, dict):
        return Preferences()
    kept: dict[str, Any] = {}
    for name in Preferences.model_fields:
        if name not in data:
            continue
        if name == "sources" and isinstance(data[name], list):
            valid = []
            for item in data[name]:
                try:
                    valid.append(_SOURCE.validate_python(item))
                except ValidationError:
                    continue
            kept[name] = valid
            continue
        try:
            Preferences.model_validate({name: data[name]})
        except ValidationError:
            continue
        kept[name] = data[name]
    try:
        return Preferences.model_validate(kept)
    except ValidationError:  # e.g. duplicate names among the valid sources
        return Preferences.model_validate({k: v for k, v in kept.items() if k != "sources"})


def save(session: Session, preferences: Preferences, now: datetime) -> None:
    row = session.get(SettingRow, PREFERENCES)
    if row is not None and session.get(SettingRow, UNREADABLE) is None:
        try:
            Preferences.model_validate_json(row.value)
        except ValidationError:
            log.warning("keeping the unreadable console settings as %r", UNREADABLE)
            _put(session, UNREADABLE, row.value, now)
    _put(session, PREFERENCES, preferences.model_dump_json(), now)
    session.flush()
    prune_tokens(session, preferences)


def has_api_key(session: Session) -> bool:
    return session.get(SettingRow, ASSISTANT_KEY) is not None


def api_key(session: Session, vault: Vault) -> str | None:
    """The stored key, opened; None when there is none or it cannot be opened (another
    secret key, ADR 0022)."""
    row = session.get(SettingRow, ASSISTANT_KEY)
    return vault.open(ASSISTANT_KEY, row.value) if row else None


def set_api_key(session: Session, key: str | None, now: datetime, vault: Vault | None) -> None:
    if key is None:
        if row := session.get(SettingRow, ASSISTANT_KEY):
            session.delete(row)
        return
    if vault is None:
        raise ValueError("a key is stored only encrypted")
    _put(session, ASSISTANT_KEY, vault.seal(ASSISTANT_KEY, key), now)


SOURCE_TOKEN = "source-token:"  # noqa: S105 (a row name)
"""Prefix of the rows holding a source's token secret (ADR 0031), sealed."""
TOKEN_BINDING = "source-token-for:"  # noqa: S105 (a row name)
"""Prefix of the rows holding what a token was entered for (not secret): a token is
used only for the address, token ID and certificate it was entered with."""


def binding(source: ProxmoxSourceConfig) -> str:
    """What a token belongs to: changing the address, the token ID or the trusted
    certificate drops the stored secret, so it can never be sent elsewhere."""
    text = f"{source.url}\n{source.token_id}\n{source.ca or ''}"
    return hashlib.sha256(text.encode()).hexdigest()


def source_token(session: Session, vault: Vault, source: ProxmoxSourceConfig) -> str | None:
    """The secret, opened, only for the configuration it was entered for."""
    row = session.get(SettingRow, SOURCE_TOKEN + source.name)
    bound = session.get(SettingRow, TOKEN_BINDING + source.name)
    if row is None or bound is None or bound.value != binding(source):
        return None
    return vault.open(SOURCE_TOKEN + source.name, row.value)


def source_token_version(session: Session, source: str) -> str | None:
    """Changes with the stored token (so the source is built again); never the secret."""
    row = session.get(SettingRow, SOURCE_TOKEN + source)
    return hashlib.sha256(row.value.encode()).hexdigest()[:16] if row else None


def source_tokens(session: Session, preferences: Preferences) -> set[str]:
    """The sources with a token stored for their current configuration."""
    rows = {
        r.key: r.value
        for r in session.scalars(
            select(SettingRow).where(
                SettingRow.key.startswith(SOURCE_TOKEN) | SettingRow.key.startswith(TOKEN_BINDING)
            )
        )
    }
    return {
        s.name
        for s in preferences.sources
        if isinstance(s, ProxmoxSourceConfig)
        and SOURCE_TOKEN + s.name in rows
        and rows.get(TOKEN_BINDING + s.name) == binding(s)
    }


def set_source_token(
    session: Session,
    source: ProxmoxSourceConfig,
    secret: str | None,
    now: datetime,
    vault: Vault | None,
) -> None:
    if secret is None:
        _drop_token(session, source.name)
        return
    if vault is None:
        raise ValueError("a token is stored only encrypted")
    _put(session, SOURCE_TOKEN + source.name, vault.seal(SOURCE_TOKEN + source.name, secret), now)
    _put(session, TOKEN_BINDING + source.name, binding(source), now)


def _drop_token(session: Session, name: str) -> None:
    for key in (SOURCE_TOKEN + name, TOKEN_BINDING + name):
        if row := session.get(SettingRow, key):
            session.delete(row)


def prune_tokens(session: Session, preferences: Preferences) -> list[str]:
    """Drop tokens of sources that are gone or whose address, token ID or certificate
    changed (every write of the settings: console, import, command line)."""
    keep = {s.name: binding(s) for s in preferences.sources if isinstance(s, ProxmoxSourceConfig)}
    dropped = []
    for row in list(
        session.scalars(select(SettingRow).where(SettingRow.key.startswith(SOURCE_TOKEN)))
    ):
        name = row.key.removeprefix(SOURCE_TOKEN)
        bound = session.get(SettingRow, TOKEN_BINDING + name)
        if name not in keep or bound is None or bound.value != keep[name]:
            _drop_token(session, name)
            dropped.append(name)
    return dropped


PUSH_KEY = "push-vapid-key"
"""The console's key for browsers' push services (ADR 0034)."""
SECRET_ROWS = (ASSISTANT_KEY, PUSH_KEY)
"""Settings rows that hold secrets (sealed by the vault), beside the source tokens."""


def reseal(session: Session, vault: Vault, now: datetime) -> int:
    """Seal plain-text secrets of older versions and secrets of an old key with the
    current one. Returns how many were written again."""
    count = 0
    tokens = session.scalars(select(SettingRow.key).where(SettingRow.key.startswith(SOURCE_TOKEN)))
    names = [*SECRET_ROWS, *tokens]
    for name in names:
        row = session.get(SettingRow, name)
        if row is not None and (sealed := vault.reseal(name, row.value)) is not None:
            row.value, row.updated_at = sealed, now
            count += 1
    return count


def get_sealed(session: Session, vault: Vault, key: str) -> str | None:
    """A secret row of ``SECRET_ROWS``, opened; None when missing or unreadable."""
    row = session.get(SettingRow, key)
    return vault.open(key, row.value) if row else None


def put_sealed(session: Session, vault: Vault, key: str, value: str, now: datetime) -> None:
    _put(session, key, vault.seal(key, value), now)


def _put(session: Session, key: str, value: str, now: datetime) -> None:
    row = session.get(SettingRow, key)
    if row is None:
        session.add(SettingRow(key=key, value=value, updated_at=now))
    else:
        row.value, row.updated_at = value, now
