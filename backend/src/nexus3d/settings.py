"""Runtime configuration, read from environment variables prefixed with ``NEXUS3D_``."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NEXUS3D_", env_file=".env", extra="ignore")

    # Loopback by default: a topology console must never be exposed unintentionally.
    host: str = "127.0.0.1"
    port: int = 8000


@lru_cache
def get_settings() -> Settings:
    return Settings()
