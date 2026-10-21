"""Load and save console settings. The AI provider's API key is stored on its own row:
it is written, used by the backend and never read back out through the API (ADR 0015)."""

from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy.orm import Session

from nexus3d.config import RESERVED_SOURCE_NAMES, SourceConfig
from nexus3d.llm.openai_compatible import validate_base_url
from nexus3d.preferences.models import SettingRow

PREFERENCES = "preferences"
ASSISTANT_KEY = "assistant_api_key"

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

    @field_validator("base_url")
    @classmethod
    def _base_url(cls, url: str | None) -> str | None:
        return None if url is None else validate_base_url(url)

    @model_validator(mode="after")
    def _complete(self) -> Self:
        if self.provider == "openai-compatible" and not (self.base_url and self.model):
            raise ValueError("an OpenAI-compatible server needs a base URL and a model")
        return self


class Preferences(_Strict):
    demo: bool | None = None
    """None: the default of the installation (on)."""
    sources: list[SourceConfig] = Field(default_factory=list, max_length=50)
    assistant: AssistantPreference = Field(default_factory=AssistantPreference)
    behind_proxy: bool = False
    """Trust forwarded headers from reverse proxies on private networks."""
    onboarding_done: bool = False

    @model_validator(mode="after")
    def _names(self) -> Self:
        names = [s.name for s in self.sources]
        if len(names) != len(set(names)):
            raise ValueError("source names must be unique")
        if reserved := RESERVED_SOURCE_NAMES & set(names):
            raise ValueError(f"source names reserved for the demo: {sorted(reserved)}")
        return self


def load(session: Session) -> Preferences:
    row = session.get(SettingRow, PREFERENCES)
    return Preferences() if row is None else Preferences.model_validate_json(row.value)


def save(session: Session, preferences: Preferences, now: datetime) -> None:
    _put(session, PREFERENCES, preferences.model_dump_json(), now)


def api_key(session: Session) -> str | None:
    row = session.get(SettingRow, ASSISTANT_KEY)
    return row.value if row else None


def set_api_key(session: Session, key: str | None, now: datetime) -> None:
    if key is None:
        if row := session.get(SettingRow, ASSISTANT_KEY):
            session.delete(row)
        return
    _put(session, ASSISTANT_KEY, key, now)


def _put(session: Session, key: str, value: str, now: datetime) -> None:
    row = session.get(SettingRow, key)
    if row is None:
        session.add(SettingRow(key=key, value=value, updated_at=now))
    else:
        row.value, row.updated_at = value, now
