"""Runtime configuration, read from environment variables prefixed with ``NEXUS3D_``."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NEXUS3D_", env_file=".env", extra="ignore")

    # Loopback by default: a topology console must never be exposed unintentionally.
    host: str = "127.0.0.1"
    port: int = 8000

    database_url: str = "sqlite:///data/nexus3d.db"

    demo: bool = True
    """Load the fictional demo scenario through the mock connector."""
    demo_scenario: str = "demo"
    simulation: bool = True
    """Offer fault simulation for the demo source (never affects real sources)."""
    sync_interval_seconds: int = Field(default=30, ge=5)

    allowed_origins: list[str] = []
    """Extra origins (e.g. ``https://nexus.example``) allowed to make changes, for reverse
    proxies that rewrite the Host header. Same-origin requests are always allowed."""
    diagnosis_max_tool_calls: int = Field(default=20, ge=1, le=20)
    """Tool calls per diagnosis run (hard limit 20)."""
    diagnosis_max_seconds: float = Field(default=90, gt=0, le=90)
    """Run time per diagnosis (hard limit 90 s)."""
    cookie_secure: bool = False
    """Mark the session cookie Secure. Enable when served over HTTPS (recommended)."""
    setup_token: str | None = Field(default=None, min_length=16)
    """Preset the one-time setup token (automation, tests). Otherwise one is generated
    and printed to the log while no account exists."""


@lru_cache
def get_settings() -> Settings:
    return Settings()
