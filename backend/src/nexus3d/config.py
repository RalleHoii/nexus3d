"""The operator's source configuration file (``NEXUS3D_CONFIG``, e.g. ``nexus.yaml``).

It declares what Nexus3d may read. It holds no secrets: probes need none, and the
Docker connector talks to a socket proxy without credentials (ADR 0013).

    sources:
      - name: websites
        kind: probe
        zone: edge
        endpoints:
          - name: shop.example
            url: https://shop.example/health
      - name: homeserver
        kind: docker
        url: http://socket-proxy:2375
        zone: homeserver
      - name: homelab
        kind: manual
        zone: homelab
        resources:
          - { name: router, type: device, check: { kind: tcp, host: 192.0.2.1, port: 443 } }
          - { name: switch, type: device, connects_to: [router] }
          - { name: lan, type: network, attributes: { subnet: 192.0.2.0/24, vlan: 10 } }
          - { name: nas, type: host, connects_to: [switch], member_of: [lan], tags: [storage] }
          - name: photos
            type: service
            runs_on: nas
            depends_on: ["websites/site:shop.example"]

The same format is the console's export (``version``, ``settings``, ``zones``; ADR 0016,
ADR 0017); in this file only ``sources`` apply.
"""

import contextlib
import ipaddress
import re
import ssl
import unicodedata
from pathlib import Path
from typing import Annotated, Any, ClassVar, Literal, Self
from urllib.parse import parse_qsl, urlsplit

import yaml
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

from nexus3d.domain import RelationType, ResourceType

NAME = r"^[a-z0-9][a-z0-9-]{0,62}$"
# Query parameters that usually carry credentials; the file must not hold secrets.
SECRET_PARAMETER = re.compile(r"(?i)(token|key|secret|pass|pwd|auth|sig|session|cred)")
RESERVED_SOURCE_NAMES = frozenset({"demo"})
RESOURCE_NAME = re.compile(r"^[^/\s](?:[^/]{0,98}[^/\s])?$")
"""Display name of a resource declared by hand; ``/`` separates source references."""
GUEST = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}/\S(?:.{0,180}\S)?$")
"""What a Docker host runs on: ``<source>/<external id>``, e.g. ``pve/lxc/100``."""
REFERENCE = re.compile(r"^(?:[^/\s](?:[^/]{0,98}[^/\s])?|[a-z0-9][a-z0-9-]{0,62}/\S(?:.*\S)?)$")
"""A name in the same source, or ``<source>/<external id>``."""
ATTRIBUTE_KEY = r"^[a-z][a-z0-9_.-]{0,39}$"
HOSTNAME = re.compile(
    r"^(?=.{1,253}\.?$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*\.?$",
    re.I,
)
MAX_DECLARED = 5000
"""Relations declared by hand over all sources; each refresh resolves them."""
TAG = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,39}$")
MAX_TAGS = 20
COLOR = r"^#[0-9a-f]{6}$"
MAX_ZONES = 500
MAX_ZONE_DEPTH = 4
"""Zones nested in zones, e.g. site > room > rack > shelf."""
HAND_RELATIONS = (
    RelationType.DEPENDS_ON,
    RelationType.RUNS_ON,
    RelationType.CONNECTS_TO,
    RelationType.MEMBER_OF,
)
"""Relation types a resource declared by hand can have (ADR 0017)."""
# Control and invisible characters (including bidirectional overrides) would make a
# name look like another one, or break lines in logs and reports.
_UNSAFE_TEXT = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff]")
# Attribute keys that usually hold credentials, matched as whole words of the key.
_SECRET_WORDS = frozenset(
    [
        "token",
        "key",
        "apikey",
        "secret",
        "password",
        "passwd",
        "passphrase",
        "pass",
        "pwd",
        "pw",
        "psk",
        "pin",
        "otp",
        "totp",
        "bearer",
        "auth",
        "authorization",
        "credential",
        "credentials",
        "cred",
        "creds",
        "community",
        "cookie",
        "sessionid",
        "signature",
        "sig",
        "private",
        "privkey",
    ]
)
_SECRET_SUFFIXES = ("password", "passwd", "secret", "token", "apikey", "privatekey")
_SECRET_VALUE = re.compile(r"(?i)[a-z][a-z0-9+.-]*://[^/\s@:]*:[^/\s@]*@|-----BEGIN ")
MAX_DOCUMENT_BYTES = 1024 * 1024
MAX_DEPTH = 12
"""Nested collections; a full export needs six."""
MAX_NODES = 100_000
"""Values in a document: room for thousands of resources, read in well under a second."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _display_text(text: str) -> str:
    if _UNSAFE_TEXT.search(text):
        raise ValueError("must not contain control or invisible characters")
    return unicodedata.normalize("NFC", text)


DisplayText = Annotated[str, AfterValidator(_display_text)]
"""Names and zones shown in the console: one line, no look-alike tricks."""


def _tags(tags: list[str]) -> list[str]:
    out: list[str] = []
    for tag in tags:
        tag = tag.strip().lower()
        if not TAG.match(tag):
            raise ValueError(
                f"a tag has 1 to 40 lowercase letters, digits, '-', '_', '.' or ':', not {tag!r}"
            )
        if tag not in out:
            out.append(tag)
    return out


Tags = Annotated[
    list[
        Annotated[
            str,
            # The rule of ``_tags`` also in the schema (finding 8 of 2026-11-05); the
            # validator keeps its own message (and lowers and trims what it gets).
            Field(
                max_length=40,
                json_schema_extra={"minLength": 1, "pattern": "^[a-z0-9][a-z0-9_.:-]{0,39}$"},
            ),
        ]
    ],
    Field(max_length=MAX_TAGS),
    AfterValidator(_tags),
]
"""For grouping and, later, alert rules: lowercase, unique, in the order given."""


def secret_key(key: str) -> bool:
    words = re.split(r"[_.-]", key.lower())
    return any(w in _SECRET_WORDS or w.endswith(_SECRET_SUFFIXES) for w in words)


def _plain_url(url: str, schemes: tuple[str, ...]) -> str:
    parts = urlsplit(url)
    if parts.scheme not in schemes or not parts.hostname:
        raise ValueError(f"must be a {' or '.join(schemes)} URL")
    if parts.username or parts.password:
        raise ValueError("must not contain credentials")
    if parts.fragment:
        raise ValueError("must not contain a fragment")
    if any(SECRET_PARAMETER.search(name) for name, _ in parse_qsl(parts.query)):
        raise ValueError("must not contain credentials in its query")
    return url


ExpectStatus = list[
    Annotated[int, Field(ge=100, le=599)] | Literal["1xx", "2xx", "3xx", "4xx", "5xx"]
]
"""What an HTTP check accepts: codes (``204``) and classes (``"2xx"``, so "only 2xx"
leaves out redirects, which the default 200 to 399 counts as healthy)."""


class EndpointConfig(_Strict):
    name: DisplayText = Field(min_length=1, max_length=200)
    """Display name, e.g. ``shop.example``; unique within the source."""
    url: str = Field(max_length=2000)
    zone: DisplayText | None = Field(default=None, max_length=100)
    expect_status: ExpectStatus = Field(default_factory=list, max_length=50)
    """Accepted HTTP status codes or classes (``"2xx"``); empty means 200 to 399."""
    tags: Tags = Field(default_factory=list)
    confirm_after: int | None = Field(default=None, ge=1, le=10)
    """Failed rounds in a row before it counts as down; default: the source's."""

    @field_validator("name")
    @classmethod
    def _name(cls, name: str) -> str:
        # Names appear in URLs of the console's API, where "." and ".." mean something.
        if any(part in (".", "..") for part in name.split("/")):
            raise ValueError("a name must not contain the parts '.' or '..'")
        return name

    @field_validator("url")
    @classmethod
    def _url(cls, url: str) -> str:
        return _plain_url(url, ("http", "https"))


class ProbeSourceConfig(_Strict):
    kind: Literal["probe"]
    name: str = Field(pattern=NAME)
    zone: DisplayText | None = Field(default=None, max_length=100)
    """Default zone of the endpoints."""
    endpoints: list[EndpointConfig] = Field(min_length=1, max_length=500)
    confirm_after: int = Field(default=2, ge=1, le=10)
    """Failed rounds in a row (each with one more try) before a check counts as down;
    until then it is unconfirmed: shown, but no incident or alert (ADR 0029 addendum)."""

    @model_validator(mode="after")
    def _unique(self) -> Self:
        names = [e.name for e in self.endpoints]
        if len(names) != len(set(names)):
            raise ValueError(f"source {self.name!r}: endpoint names must be unique")
        return self


class DockerSourceConfig(_Strict):
    kind: Literal["docker"]
    name: str = Field(pattern=NAME)
    url: str = Field(max_length=2000)
    """The filtering socket proxy, e.g. ``http://socket-proxy:2375``. Never the raw
    Docker socket: access to it equals root on the host (ADR 0004)."""
    zone: DisplayText | None = Field(default=None, max_length=100)
    runs_on: str | None = Field(default=None, max_length=200)
    """The VM, container or host of another source this Docker host is (ADR 0017
    addendum): ``<source>/<external id>``, e.g. ``pve/lxc/100``. Its containers then run
    on that guest, and stand in its zone unless a zone is set."""
    merged: bool = True
    """With ``runs_on``: shown as one resource with that guest, which also gets Docker's
    signals and details (homelab test 2026-11-03); false keeps two linked ones."""

    @model_validator(mode="after")
    def _guest(self) -> Self:
        _check_guest(self.name, self.runs_on)
        return self

    @field_validator("url")
    @classmethod
    def _url(cls, url: str) -> str:
        if url.startswith(("unix:", "/")):
            raise ValueError("use a filtering socket proxy, never the Docker socket itself")
        parts = urlsplit(_plain_url(url, ("http",)))
        if parts.path not in ("", "/") or parts.query:
            raise ValueError("must be the proxy's base URL, e.g. http://socket-proxy:2375")
        return url


def _check_guest(name: str, runs_on: str | None) -> None:
    if runs_on is None:
        return
    if not GUEST.fullmatch(runs_on) or _UNSAFE_TEXT.search(runs_on):
        raise ValueError("runs_on is <source>/<external id> of another source, e.g. pve/lxc/100")
    if runs_on.split("/", 1)[0] == name:
        raise ValueError("a Docker host cannot run on a resource of its own source")


TOKEN_ID = r"^[A-Za-z0-9._-]{1,64}@[A-Za-z0-9._-]{1,64}![A-Za-z0-9._-]{1,64}$"  # noqa: S105 (a pattern)
"""A Proxmox API token: ``user@realm!name``."""
MAX_CA = 20_000


class ProxmoxSourceConfig(_Strict):
    """A Proxmox VE host or cluster read through its API with a token (ADR 0031): only
    GET of the cluster's resources. The token's secret lives encrypted in the database
    and is never exported."""

    kind: Literal["proxmox"]
    name: str = Field(pattern=NAME)
    url: str = Field(max_length=2000)
    """The API's base URL, e.g. ``https://pve.example:8006``."""
    token_id: str = Field(pattern=TOKEN_ID, max_length=200)
    ca: str | None = Field(default=None, max_length=MAX_CA)
    """The certificate authority to trust, in PEM (Proxmox's own:
    ``/etc/pve/pve-root-ca.pem``); without it the system's."""
    zone: DisplayText | None = Field(default=None, max_length=100)

    @field_validator("url")
    @classmethod
    def _url(cls, url: str) -> str:
        parts = urlsplit(_plain_url(url, ("https",)))
        if parts.path not in ("", "/") or parts.query:
            raise ValueError("must be the API's base URL, e.g. https://pve.example:8006")
        return url.rstrip("/")

    @field_validator("ca")
    @classmethod
    def _ca(cls, ca: str | None) -> str | None:
        if ca is None or not ca.strip():
            return None
        if "-----BEGIN CERTIFICATE-----" not in ca:
            raise ValueError("must be a certificate in PEM")
        try:
            ssl.create_default_context(cadata=ca.strip())
        except (ssl.SSLError, ValueError):
            raise ValueError("is not a readable certificate") from None
        return ca.strip()


MAC = re.compile(r"^[0-9a-f]{2}(?::[0-9a-f]{2}){5}$")
MAX_EXCLUDED = 4096


def mac_address(value: str) -> str:
    """A hardware address in the agent's form: lower case, colons."""
    mac = value.strip().lower().replace("-", ":")
    if not MAC.match(mac):
        raise ValueError("must be a hardware address like 02:00:00:00:00:01")
    return mac


MacAddress = Annotated[str, AfterValidator(mac_address)]


class AgentSourceConfig(_Strict):
    """A server read through a Nexus3d agent (ADR 0025). The name, zone and discovery
    settings (ADR 0027): the agent's key and join token live in the database and are
    never exported."""

    kind: Literal["agent"]
    name: str = Field(pattern=NAME)
    zone: DisplayText | None = Field(default=None, max_length=100)
    runs_on: str | None = Field(default=None, max_length=200)
    """As for a Docker host: the guest of another source this server is."""
    merged: bool = True
    """As for a Docker host: shown as one resource with that guest."""

    @model_validator(mode="after")
    def _guest(self) -> Self:
        _check_guest(self.name, self.runs_on)
        return self

    discovery: bool = True
    """Show the devices the host's kernel knows as neighbours (ADR 0027)."""
    excluded: list[MacAddress] = Field(default_factory=list, max_length=MAX_EXCLUDED)
    """Hardware addresses never shown as discovered devices."""

    @field_validator("excluded")
    @classmethod
    def _unique(cls, excluded: list[str]) -> list[str]:
        return sorted(set(excluded))


def _host(host: str) -> str:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if not HOSTNAME.match(host):
            raise ValueError("must be a host name or an IP address") from None
    return host


class HttpCheck(_Strict):
    kind: Literal["http"]
    url: str = Field(max_length=2000)
    expect_status: ExpectStatus = Field(default_factory=list, max_length=50)
    """Accepted HTTP status codes or classes (``"2xx"``); empty means 200 to 399."""

    @field_validator("url")
    @classmethod
    def _url(cls, url: str) -> str:
        return _plain_url(url, ("http", "https"))


class TcpCheck(_Strict):
    """Connects and closes at once: the port answers, nothing is sent."""

    kind: Literal["tcp"]
    host: str = Field(max_length=253)
    port: int = Field(ge=1, le=65535)

    @field_validator("host")
    @classmethod
    def _host(cls, host: str) -> str:
        return _host(host)


Check = Annotated[HttpCheck | TcpCheck, Field(discriminator="kind")]
AttributeValue = (
    Annotated[DisplayText, Field(max_length=200)]
    | Annotated[int, Field(ge=-(2**53), le=2**53)]  # also exact in JavaScript
    | bool
)


Reference = Annotated[DisplayText, Field(min_length=1, max_length=200)]
"""A name in the same source, or ``<source>/<external id>`` of a resource of another
source (e.g. ``websites/site:shop.example``)."""


def _network_attributes(attributes: dict[str, Any]) -> dict[str, Any]:
    """A network's ``subnet`` and ``vlan``, written one way when they are a network and a
    VLAN number. Other values stay as they are: they were free text before (ADR 0017)."""
    out = dict(attributes)
    subnet = out.get("subnet")
    if isinstance(subnet, str):
        with contextlib.suppress(ValueError):
            out["subnet"] = str(ipaddress.ip_network(subnet.strip(), strict=False))
    vlan = out.get("vlan")
    if isinstance(vlan, (int, str)) and not isinstance(vlan, bool):
        text = str(vlan).strip()
        if text.isdigit() and len(text) <= 4 and 1 <= int(text) <= 4094:
            out["vlan"] = int(text)
    return out


class ManualResource(_Strict):
    # The rule of ``_name`` also in the schema (finding 8 of 2026-11-05); the validator
    # keeps its own message.
    name: DisplayText = Field(
        json_schema_extra={"minLength": 1, "maxLength": 100, "pattern": RESOURCE_NAME.pattern}
    )
    type: ResourceType
    zone: DisplayText | None = Field(default=None, max_length=100)
    """Default: the zone of the source."""
    attributes: dict[Annotated[str, Field(pattern=ATTRIBUTE_KEY)], AttributeValue] = Field(
        default_factory=dict, max_length=20
    )
    check: Check | None = None
    """Without a check the status is unknown, never assumed."""
    depends_on: list[Reference] = Field(default_factory=list, max_length=50)
    """What fails when this fails: names in this source, or ``<source>/<external id>``."""
    runs_on: Reference | None = None
    """The host or hypervisor this runs on (a container on a host, a VM on Proxmox)."""
    connects_to: list[Reference] = Field(default_factory=list, max_length=50)
    """Where it is plugged in: a switch, a router, an access point."""
    member_of: list[Reference] = Field(default_factory=list, max_length=50)
    """Networks it belongs to; informational, a network's failure is not propagated."""
    tags: Tags = Field(default_factory=list)

    @field_validator("attributes")
    @classmethod
    def _no_secrets(cls, attributes: dict[str, Any]) -> dict[str, Any]:
        if secret := [k for k in attributes if secret_key(k)]:
            raise ValueError(f"attributes must not hold credentials: {', '.join(secret)}")
        if secret := [
            k for k, v in attributes.items() if isinstance(v, str) and _SECRET_VALUE.search(v)
        ]:
            raise ValueError(f"attribute values must not hold credentials: {', '.join(secret)}")
        return attributes

    @model_validator(mode="before")
    @classmethod
    def _network(cls, data: Any) -> Any:
        if (
            isinstance(data, dict)
            and data.get("type") == ResourceType.NETWORK
            and isinstance(data.get("attributes"), dict)
        ):
            return {**data, "attributes": _network_attributes(data["attributes"])}
        return data

    @field_validator("name")
    @classmethod
    def _name(cls, name: str) -> str:
        if not RESOURCE_NAME.match(name) or name in (".", ".."):
            raise ValueError(
                "a name has 1 to 100 characters, no '/', is not '.' or '..', and has no "
                "space at the start or end"
            )
        return name

    @field_validator("depends_on", "connects_to", "member_of")
    @classmethod
    def _references(cls, refs: list[str]) -> list[str]:
        if bad := [r for r in refs if not REFERENCE.match(r)]:
            raise ValueError(f"write a reference as a name or as <source>/<id>, not {bad[0]!r}")
        if len(refs) != len(set(refs)):
            raise ValueError("references must be unique")
        return refs

    @field_validator("runs_on")
    @classmethod
    def _runs_on(cls, ref: str | None) -> str | None:
        if ref is not None and not REFERENCE.match(ref):
            raise ValueError(f"write a reference as a name or as <source>/<id>, not {ref!r}")
        return ref

    def relations(self) -> list[tuple[RelationType, str]]:
        """Every relation this resource declares, as (type, reference)."""
        out = [(RelationType.DEPENDS_ON, r) for r in self.depends_on]
        if self.runs_on is not None:
            out.append((RelationType.RUNS_ON, self.runs_on))
        out += [(RelationType.CONNECTS_TO, r) for r in self.connects_to]
        out += [(RelationType.MEMBER_OF, r) for r in self.member_of]
        return out


class ManualSourceConfig(_Strict):
    kind: Literal["manual"]
    name: str = Field(pattern=NAME)
    zone: DisplayText | None = Field(default=None, max_length=100)
    resources: list[ManualResource] = Field(default_factory=list, max_length=1000)
    confirm_after: int = Field(default=2, ge=1, le=10)
    """As for probes: failed rounds in a row before a check counts as down."""

    @model_validator(mode="after")
    def _references(self) -> Self:
        names = [r.name for r in self.resources]
        if len(names) != len(set(names)):
            raise ValueError(f"source {self.name!r}: resource names must be unique")
        known = set(names)
        own = f"{self.name}/"
        for r in self.resources:
            for kind, ref in r.relations():
                local = ref.removeprefix(own)  # the explicit form of a name in this source
                if local == r.name:
                    raise ValueError(f"{r.name!r} cannot refer to itself ({kind.value})")
                if "/" not in local and local not in known:
                    raise ValueError(
                        f"{r.name!r} refers to unknown resource {ref!r} ({kind.value})"
                    )
        return self


def check_declared(sources: list[Any]) -> None:
    """Bounds the relations declared by hand over all sources."""
    total = sum(
        len(r.relations())
        for s in sources
        if isinstance(s, ManualSourceConfig)
        for r in s.resources
    )
    if total > MAX_DECLARED:
        raise ValueError(f"more than {MAX_DECLARED} relations declared by hand ({total})")


class ZoneConfig(_Strict):
    """A zone as an object of its own (ADR 0017). Resources name their zone; a zone
    that no resource names yet can exist, and one that is not declared still works."""

    name: DisplayText = Field(
        min_length=1, max_length=100, json_schema_extra={"pattern": r"^\S(?:.*\S)?$"}
    )
    color: str | None = Field(default=None, pattern=COLOR)
    description: DisplayText | None = Field(default=None, max_length=200)
    parent: DisplayText | None = Field(default=None, max_length=100)
    """The zone this one is part of, e.g. a rack in a site."""

    @field_validator("name")
    @classmethod
    def _name(cls, name: str) -> str:
        if name != name.strip():
            raise ValueError("a zone name has no space at the start or end")
        return name


def check_zones(zones: list[ZoneConfig]) -> None:
    """Unique names; parents are declared zones, without cycles, at most four deep."""
    names = [z.name for z in zones]
    if len(names) != len(set(names)):
        raise ValueError("zone names must be unique")
    parent = {z.name: z.parent for z in zones}
    for z in zones:
        if z.parent is not None and z.parent not in parent:
            raise ValueError(f"zone {z.name!r}: unknown parent zone {z.parent!r}")
        seen = [z.name]
        at = z.parent
        while at is not None:
            if at in seen:
                raise ValueError(f"zone {z.name!r} is nested in itself")
            seen.append(at)
            at = parent.get(at)
        if len(seen) > MAX_ZONE_DEPTH:
            raise ValueError(f"zone {z.name!r} is nested deeper than {MAX_ZONE_DEPTH} levels")


SourceConfig = Annotated[
    ProbeSourceConfig
    | DockerSourceConfig
    | AgentSourceConfig
    | ManualSourceConfig
    | ProxmoxSourceConfig,
    Field(discriminator="kind"),
]


class ExportedAssistant(_Strict):
    provider: Literal["none", "anthropic", "openai-compatible"] = "none"
    model: str | None = Field(default=None, max_length=200)
    base_url: str | None = Field(default=None, max_length=500)
    effort: Literal["low", "medium", "high", "xhigh", "max"] = "high"
    preset: str | None = Field(default=None, max_length=40)
    require_zdr: bool = False


Theme = Literal["neon", "miniature", "holo", "mono"]
"""Looks of the console and the city (ADR 0018): Neon night, Miniature, Holo blueprint,
Black and white."""

BACKUP_INTERVALS = (0, 6, 12, 24, 48, 168)
"""Hours between automatic database copies the console offers; 0 is off."""


class ExportedBackup(_Strict):
    """How often the database is copied and how many copies stay. The folder is not
    exported: it belongs to the machine."""

    interval_hours: float = Field(default=24, ge=0, le=24 * 30)
    keep: int = Field(default=7, ge=1, le=365)

    @field_validator("interval_hours")
    @classmethod
    def _hourly_at_most(cls, value: float) -> float:
        # The copy loop looks once an hour: a shorter interval would not be kept.
        if 0 < value < 1:
            raise ValueError("copies are at most hourly: 0 (off) or at least 1 hour")
        return value


def every(hours: float) -> str:
    """An interval between copies in words."""
    return "off" if hours <= 0 else f"every {hours:g} h"


MAX_NOTES = 2000


def check_notes(notes: str | None) -> str | None:
    """The administrators' instructions for the assistant: plain text and lines, no
    invisible or direction-changing characters, not the marks that frame them."""
    if notes is None or not notes.strip():
        return None
    for c in notes:
        if c in "\n\t":
            continue
        if unicodedata.category(c) in ("Cc", "Cf", "Co", "Cs"):
            raise ValueError("notes take text, lines and tabs only")
    if "<<<" in notes or ">>>" in notes:
        raise ValueError("notes cannot contain <<< or >>>")
    return notes.strip()


Notes = Annotated[str, Field(max_length=MAX_NOTES), AfterValidator(check_notes)]


class ExportedSettings(_Strict):
    """Console settings in an export; never secrets (the API key is entered again)."""

    demo: bool | None = None
    behind_proxy: bool | None = None
    assistant: ExportedAssistant | None = None
    backup: ExportedBackup | None = None
    ai_enabled: bool | None = None
    """False: AI switched off (ADR 0026). Exported only then."""
    theme_default: Theme | None = None
    """The installation's theme (ADR 0018). Exported only when set."""
    assistant_notes: Notes | None = None
    """The administrators' instructions for the assistant (ADR 0026). Only when set."""


MAX_SCENARIOS = 50
MAX_STEPS = 50
MAX_SCENARIO_SECONDS = 3600
SOURCE_REFERENCE = r"^[a-z0-9][a-z0-9-]{0,62}/\S(?:.{0,398}\S)?$"
"""``<source>/<external id>``: a resource of any source (ADR 0016)."""


class ScenarioStep(_Strict):
    """One step of a rehearsal (ADR 0028): at ``at`` seconds, a resource's simulated
    status; "healthy" ends its simulated failure."""

    at: int = Field(ge=0, le=MAX_SCENARIO_SECONDS)
    resource: str = Field(pattern=SOURCE_REFERENCE, max_length=400)
    status: Literal["down", "degraded", "healthy"]
    detail: DisplayText | None = Field(default=None, max_length=200)


class ScenarioConfig(_Strict):
    """A rehearsal of failures on the own inventory (ADR 0028)."""

    name: str = Field(pattern=NAME)
    title: DisplayText = Field(min_length=1, max_length=100)
    description: DisplayText | None = Field(default=None, max_length=300)
    duration: int = Field(default=600, ge=60, le=MAX_SCENARIO_SECONDS)
    """Seconds; afterwards everything the scenario set is cleared."""
    steps: list[ScenarioStep] = Field(min_length=1, max_length=MAX_STEPS)

    @field_validator("steps")
    @classmethod
    def _sorted(cls, steps: list[ScenarioStep]) -> list[ScenarioStep]:
        return sorted(steps, key=lambda s: s.at)

    @model_validator(mode="after")
    def _within(self) -> Self:
        if any(s.at > self.duration for s in self.steps):
            raise ValueError("every step must be within the scenario's duration")
        return self


def check_scenarios(scenarios: list[ScenarioConfig]) -> None:
    names = [s.name for s in scenarios]
    if len(names) != len(set(names)):
        raise ValueError("scenario names must be unique")


class NexusConfig(_Strict):
    version: Literal[1] = 1
    settings: ExportedSettings | None = None
    """Only used when imported in the console; ignored in ``nexus.yaml``."""
    zones: list[ZoneConfig] = Field(default_factory=list, max_length=MAX_ZONES)
    """Only used when imported in the console; ignored in ``nexus.yaml``."""
    scenarios: list[ScenarioConfig] = Field(default_factory=list, max_length=MAX_SCENARIOS)
    """Rehearsals (ADR 0028); only used when imported in the console."""
    sources: list[SourceConfig] = Field(default_factory=list)

    @field_validator("version", mode="before")
    @classmethod
    def _version(cls, version: object) -> object:
        if isinstance(version, bool) or version != 1:
            raise ValueError("unknown format version: this server reads version 1")
        return version

    @model_validator(mode="after")
    def _unique(self) -> Self:
        names = [s.name for s in self.sources]
        if len(names) != len(set(names)):
            raise ValueError("source names must be unique")
        reserved = RESERVED_SOURCE_NAMES & set(names)
        if reserved:
            raise ValueError(f"source names reserved for the demo: {sorted(reserved)}")
        check_declared(self.sources)
        check_zones(self.zones)
        check_scenarios(self.scenarios)
        return self


# YAML 1.1 reads `0x…`, `0o…`, `1:30:00` (base 60) and dates as numbers; base 60 and
# huge integers cost quadratic time, so untrusted documents resolve only plain decimals.
_INT = re.compile(r"^[-+]?(0|[1-9][0-9]{0,17})$")
_FLOAT = re.compile(
    r"^[-+]?(([0-9]{1,30}\.[0-9]{0,30}|\.[0-9]{1,30})([eE][-+]?[0-9]{1,3})?"
    r"|[0-9]{1,30}[eE][-+]?[0-9]{1,3})$"
)
_FLOAT_WORDS = re.compile(r"^([-+]?\.(inf|Inf|INF)|\.(nan|NaN|NAN))$")


_BOOL = re.compile(
    r"^(yes|Yes|YES|no|No|NO|true|True|TRUE|false|False|FALSE|on|On|ON|off|Off|OFF)$"
)
_NULL = re.compile(r"^(~|null|Null|NULL|)$")
# libyaml parses in C; the pure-Python parser is the fallback where it is missing.
_SafeBase: Any = yaml.CSafeLoader if yaml.__with_libyaml__ else yaml.SafeLoader


class _UntrustedLoader(_SafeBase):  # type: ignore[misc]
    """Safe YAML whose implicit types are bool, null, decimal integers and plain floats.
    Everything else stays a string."""

    yaml_implicit_resolvers: ClassVar[dict[str, list[tuple[str, re.Pattern[str]]]]] = {}


for _tag, _regexp, _first in (
    ("bool", _BOOL, list("yYnNtTfFoO")),
    ("null", _NULL, ["~", "n", "N", ""]),
    ("int", _INT, list("-+0123456789")),
    ("float", _FLOAT, list("-+0123456789.")),
    ("float", _FLOAT_WORDS, list("-+.")),
):
    _UntrustedLoader.add_implicit_resolver(f"tag:yaml.org,2002:{_tag}", _regexp, _first)


def _event_error(problem: str, event: yaml.Event) -> ValueError:
    mark = event.start_mark
    where = f" (line {mark.line + 1}, column {mark.column + 1})" if mark else ""
    return ValueError(f"{problem}{where}")


def _scan(text: str) -> None:
    """Refuses, before anything is built, what could make parsing expensive or the result
    surprising: aliases and anchors (an alias "bomb" expands a small file into
    gigabytes), tags, several documents, deep nesting and too many values."""
    depth = nodes = documents = 0
    loader = _UntrustedLoader(text)
    try:
        while (event := loader.get_event()) is not None:
            if isinstance(event, yaml.AliasEvent) or getattr(event, "anchor", None):
                raise _event_error("anchors and aliases are not allowed", event)
            if isinstance(event, yaml.DocumentStartEvent):
                documents += 1
                if documents > 1:
                    raise _event_error("only one document is allowed", event)
                if event.tags:
                    raise _event_error("tag directives are not allowed", event)
            if isinstance(event, yaml.NodeEvent):
                if getattr(event, "tag", None):
                    raise _event_error("tags are not allowed", event)
                nodes += 1
                if nodes > MAX_NODES:
                    raise _event_error(f"more than {MAX_NODES} values", event)
            if isinstance(event, yaml.CollectionStartEvent):
                depth += 1
                if depth > MAX_DEPTH:
                    raise _event_error(f"nested deeper than {MAX_DEPTH} levels", event)
            elif isinstance(event, yaml.CollectionEndEvent):
                depth -= 1
    finally:
        loader.dispose()


def parse_document(text: str) -> Any:
    """YAML (or JSON) from an untrusted source: bounded size, depth and number of values,
    no aliases, no tags, only plain implicit types. Raises ``ValueError`` with a readable
    reason; parsing a document within the limits takes well under a second."""
    if len(text.encode("utf-8", "surrogatepass")) > MAX_DOCUMENT_BYTES:
        raise ValueError(f"larger than {MAX_DOCUMENT_BYTES // 1024} KiB")
    try:
        _scan(text)
        data = yaml.load(text, Loader=_UntrustedLoader)  # noqa: S506 - safe loader, checked
    except yaml.MarkedYAMLError as exc:
        mark = exc.problem_mark
        where = f" (line {mark.line + 1}, column {mark.column + 1})" if mark else ""
        problem = exc.problem or exc.context or "invalid YAML"
        if "nesting depth" in problem:  # libyaml's own limit (PyYAML 6.0.4) comes first
            problem = f"nested deeper than {MAX_DEPTH} levels"
        raise ValueError(f"{problem}{where}") from None
    except yaml.YAMLError as exc:
        raise ValueError(str(exc).splitlines()[0] if str(exc) else "invalid YAML") from None
    except (RecursionError, MemoryError):
        raise ValueError("too complex to read") from None
    except UnicodeError:
        raise ValueError("not valid UTF-8 text") from None
    return {} if data is None else data


def load_config(path: Path) -> NexusConfig:
    """The operator's own file: trusted like the server's other settings, so read as it
    always was (``yaml.safe_load``, anchors allowed). Errors name the file."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise ValueError(
            f"{path}: {str(exc).splitlines()[0] if str(exc) else 'unreadable'}"
        ) from None
    return NexusConfig.model_validate({} if data is None else data)
