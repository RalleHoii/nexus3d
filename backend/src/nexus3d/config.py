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
from pathlib import Path
from typing import Annotated, Any, Literal, Self
from urllib.parse import parse_qsl, urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from nexus3d.domain import ResourceType

NAME = r"^[a-z0-9][a-z0-9-]{0,62}$"
# Query parameters that usually carry credentials; the file must not hold secrets.
SECRET_PARAMETER = re.compile(r"(?i)(token|key|secret|pass|pwd|auth|sig|session|cred)")
RESERVED_SOURCE_NAMES = frozenset({"demo"})
RESOURCE_NAME = r"^[^/\s][^/]{0,99}$"
"""Display name of a resource declared by hand; ``/`` separates source references."""
ATTRIBUTE_KEY = r"^[a-z][a-z0-9_.-]{0,39}$"
HOSTNAME = re.compile(
    r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$",
    re.I,
)
MAX_DOCUMENT_BYTES = 1024 * 1024
MAX_DEPTH = 12


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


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
    name: str = Field(min_length=1, max_length=200)
    """Display name, e.g. ``shop.example``; unique within the source."""
    url: str = Field(max_length=2000)
    zone: str | None = Field(default=None, max_length=100)
    expect_status: list[Annotated[int, Field(ge=100, le=599)]] = Field(default_factory=list)
    """Accepted HTTP status codes; empty means 200 to 399."""

    @field_validator("url")
    @classmethod
    def _url(cls, url: str) -> str:
        return _plain_url(url, ("http", "https"))


class ProbeSourceConfig(_Strict):
    kind: Literal["probe"]
    name: str = Field(pattern=NAME)
    zone: str | None = Field(default=None, max_length=100)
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
    zone: str | None = Field(default=None, max_length=100)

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
AttributeValue = Annotated[str, Field(max_length=200)] | int | bool


class ManualResource(_Strict):
    name: str = Field(pattern=RESOURCE_NAME)
    type: ResourceType
    zone: str | None = Field(default=None, max_length=100)
    """Default: the zone of the source."""
    attributes: dict[Annotated[str, Field(pattern=ATTRIBUTE_KEY)], AttributeValue] = Field(
        default_factory=dict, max_length=20
    )
    check: Check | None = None
    """Without a check the status is unknown, never assumed."""
    depends_on: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(
        default_factory=list, max_length=50
    )
    """Names in this source, or ``<source>/<external id>`` of a resource of another
    source (e.g. ``websites/site:shop.example``)."""

    @field_validator("attributes")
    @classmethod
    def _no_secrets(cls, attributes: dict[str, Any]) -> dict[str, Any]:
        if secret := [k for k in attributes if SECRET_PARAMETER.search(k)]:
            raise ValueError(f"attributes must not hold credentials: {', '.join(secret)}")
        return attributes


class ManualSourceConfig(_Strict):
    kind: Literal["manual"]
    name: str = Field(pattern=NAME)
    zone: str | None = Field(default=None, max_length=100)
    resources: list[ManualResource] = Field(default_factory=list, max_length=1000)

    @model_validator(mode="after")
    def _references(self) -> Self:
        names = [r.name for r in self.resources]
        if len(names) != len(set(names)):
            raise ValueError(f"source {self.name!r}: resource names must be unique")
        known = set(names)
        for r in self.resources:
            for ref in r.depends_on:
                if ref == r.name:
                    raise ValueError(f"{r.name!r} cannot depend on itself")
                if "/" not in ref and ref not in known:
                    raise ValueError(f"{r.name!r} depends on unknown resource {ref!r}")
        return self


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

    @model_validator(mode="after")
    def _unique(self) -> Self:
        names = [s.name for s in self.sources]
        if len(names) != len(set(names)):
            raise ValueError("source names must be unique")
        reserved = RESERVED_SOURCE_NAMES & set(names)
        if reserved:
            raise ValueError(f"source names reserved for the demo: {sorted(reserved)}")
        return self


class _NoAliasLoader(yaml.SafeLoader):
    """Safe YAML without anchors and aliases: an alias "bomb" (billion laughs) cannot
    expand a small file into gigabytes."""

    def compose_node(self, parent: Any, index: Any) -> Any:
        if self.check_event(yaml.AliasEvent):
            raise yaml.YAMLError("anchors and aliases are not allowed")
        event = self.peek_event()  # type: ignore[no-untyped-call]
        if getattr(event, "anchor", None):
            raise yaml.YAMLError("anchors and aliases are not allowed")
        return super().compose_node(parent, index)


def _depth(value: Any, level: int = 0) -> int:
    if level > MAX_DEPTH:
        return level
    if isinstance(value, dict):
        return max((_depth(v, level + 1) for v in value.values()), default=level)
    if isinstance(value, list):
        return max((_depth(v, level + 1) for v in value), default=level)
    return level


def parse_document(text: str) -> Any:
    """YAML (or JSON) from an untrusted source: bounded size and depth, no aliases, no
    tags beyond the safe ones. Raises ``ValueError`` with a readable reason."""
    if len(text.encode("utf-8")) > MAX_DOCUMENT_BYTES:
        raise ValueError(f"larger than {MAX_DOCUMENT_BYTES // 1024} KiB")
    try:
        data = yaml.load(text, Loader=_NoAliasLoader)  # noqa: S506 - SafeLoader subclass
    except yaml.MarkedYAMLError as exc:
        mark = exc.problem_mark
        where = f" (line {mark.line + 1}, column {mark.column + 1})" if mark else ""
        raise ValueError(f"{exc.problem or exc.context or 'invalid YAML'}{where}") from None
    except yaml.YAMLError as exc:
        raise ValueError(str(exc).splitlines()[0] if str(exc) else "invalid YAML") from None
    if _depth(data) > MAX_DEPTH:
        raise ValueError(f"nested deeper than {MAX_DEPTH} levels")
    return {} if data is None else data


def load_config(path: Path) -> NexusConfig:
    return NexusConfig.model_validate(parse_document(path.read_text(encoding="utf-8")))
