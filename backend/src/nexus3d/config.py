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
"""

import re
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import parse_qsl, urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

NAME = r"^[a-z0-9][a-z0-9-]{0,62}$"
# Query parameters that usually carry credentials; the file must not hold secrets.
SECRET_PARAMETER = re.compile(r"(?i)(token|key|secret|pass|pwd|auth|sig|session|cred)")
RESERVED_SOURCE_NAMES = frozenset({"demo"})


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


SourceConfig = Annotated[ProbeSourceConfig | DockerSourceConfig, Field(discriminator="kind")]


class NexusConfig(_Strict):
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


def load_config(path: Path) -> NexusConfig:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return NexusConfig.model_validate(data)
