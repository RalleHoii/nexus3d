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
          - { name: nas, type: host, depends_on: [router] }
          - { name: photos, type: service, depends_on: [nas, "websites/site:shop.example"] }

The same format is the console's export (``version``, ``settings``; ADR 0016); in this
file only ``sources`` apply.
"""

import ipaddress
import re
import unicodedata
from pathlib import Path
from typing import Annotated, Any, ClassVar, Literal, Self
from urllib.parse import parse_qsl, urlsplit

import yaml
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

from nexus3d.domain import ResourceType

NAME = r"^[a-z0-9][a-z0-9-]{0,62}$"
# Query parameters that usually carry credentials; the file must not hold secrets.
SECRET_PARAMETER = re.compile(r"(?i)(token|key|secret|pass|pwd|auth|sig|session|cred)")
RESERVED_SOURCE_NAMES = frozenset({"demo"})
RESOURCE_NAME = re.compile(r"^[^/\s](?:[^/]{0,98}[^/\s])?$")
"""Display name of a resource declared by hand; ``/`` separates source references."""
REFERENCE = re.compile(r"^(?:[^/\s](?:[^/]{0,98}[^/\s])?|[a-z0-9][a-z0-9-]{0,62}/\S(?:.*\S)?)$")
"""A name in the same source, or ``<source>/<external id>``."""
ATTRIBUTE_KEY = r"^[a-z][a-z0-9_.-]{0,39}$"
HOSTNAME = re.compile(
    r"^(?=.{1,253}\.?$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*\.?$",
    re.I,
)
MAX_DECLARED = 5000
"""Dependencies declared by hand over all sources; each refresh resolves them."""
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


class EndpointConfig(_Strict):
    name: DisplayText = Field(min_length=1, max_length=200)
    """Display name, e.g. ``shop.example``; unique within the source."""
    url: str = Field(max_length=2000)
    zone: DisplayText | None = Field(default=None, max_length=100)
    expect_status: list[Annotated[int, Field(ge=100, le=599)]] = Field(default_factory=list)
    """Accepted HTTP status codes; empty means 200 to 399."""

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

    @field_validator("url")
    @classmethod
    def _url(cls, url: str) -> str:
        if url.startswith(("unix:", "/")):
            raise ValueError("use a filtering socket proxy, never the Docker socket itself")
        parts = urlsplit(_plain_url(url, ("http",)))
        if parts.path not in ("", "/") or parts.query:
            raise ValueError("must be the proxy's base URL, e.g. http://socket-proxy:2375")
        return url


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
    expect_status: list[Annotated[int, Field(ge=100, le=599)]] = Field(default_factory=list)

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


class ManualResource(_Strict):
    name: DisplayText
    type: ResourceType
    zone: DisplayText | None = Field(default=None, max_length=100)
    """Default: the zone of the source."""
    attributes: dict[Annotated[str, Field(pattern=ATTRIBUTE_KEY)], AttributeValue] = Field(
        default_factory=dict, max_length=20
    )
    check: Check | None = None
    """Without a check the status is unknown, never assumed."""
    depends_on: list[Annotated[DisplayText, Field(min_length=1, max_length=200)]] = Field(
        default_factory=list, max_length=50
    )
    """Names in this source, or ``<source>/<external id>`` of a resource of another
    source (e.g. ``websites/site:shop.example``)."""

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

    @field_validator("name")
    @classmethod
    def _name(cls, name: str) -> str:
        if not RESOURCE_NAME.match(name) or name in (".", ".."):
            raise ValueError(
                "a name has 1 to 100 characters, no '/', is not '.' or '..', and has no "
                "space at the start or end"
            )
        return name

    @field_validator("depends_on")
    @classmethod
    def _references(cls, refs: list[str]) -> list[str]:
        if bad := [r for r in refs if not REFERENCE.match(r)]:
            raise ValueError(f"write a dependency as a name or as <source>/<id>, not {bad[0]!r}")
        if len(refs) != len(set(refs)):
            raise ValueError("dependencies must be unique")
        return refs


class ManualSourceConfig(_Strict):
    kind: Literal["manual"]
    name: str = Field(pattern=NAME)
    zone: DisplayText | None = Field(default=None, max_length=100)
    resources: list[ManualResource] = Field(default_factory=list, max_length=1000)

    @model_validator(mode="after")
    def _references(self) -> Self:
        names = [r.name for r in self.resources]
        if len(names) != len(set(names)):
            raise ValueError(f"source {self.name!r}: resource names must be unique")
        known = set(names)
        own = f"{self.name}/"
        for r in self.resources:
            for ref in r.depends_on:
                local = ref.removeprefix(own)  # the explicit form of a name in this source
                if local == r.name:
                    raise ValueError(f"{r.name!r} cannot depend on itself")
                if "/" not in local and local not in known:
                    raise ValueError(f"{r.name!r} depends on unknown resource {ref!r}")
        return self


def check_declared(sources: list[Any]) -> None:
    """Bounds the dependencies declared by hand over all sources."""
    total = sum(
        len(r.depends_on) for s in sources if isinstance(s, ManualSourceConfig) for r in s.resources
    )
    if total > MAX_DECLARED:
        raise ValueError(f"more than {MAX_DECLARED} dependencies declared by hand ({total})")


SourceConfig = Annotated[
    ProbeSourceConfig | DockerSourceConfig | ManualSourceConfig, Field(discriminator="kind")
]


class ExportedAssistant(_Strict):
    provider: Literal["none", "anthropic", "openai-compatible"] = "none"
    model: str | None = Field(default=None, max_length=200)
    base_url: str | None = Field(default=None, max_length=500)
    effort: Literal["low", "medium", "high", "xhigh", "max"] = "high"


class ExportedSettings(_Strict):
    """Console settings in an export; never secrets (the API key is entered again)."""

    demo: bool | None = None
    behind_proxy: bool | None = None
    assistant: ExportedAssistant | None = None


class NexusConfig(_Strict):
    version: Literal[1] = 1
    settings: ExportedSettings | None = None
    """Only used when imported in the console; ignored in ``nexus.yaml``."""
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
        raise ValueError(f"{exc.problem or exc.context or 'invalid YAML'}{where}") from None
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
