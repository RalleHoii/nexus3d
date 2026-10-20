"""Composition root for infrastructure sources: builds connectors from settings
and keeps the inventory in sync with them."""

import asyncio
import logging
from dataclasses import dataclass

from nexus3d.connectors.base import CapabilityNotSupportedError, Connector
from nexus3d.connectors.mock import MockConnector, load_scenario
from nexus3d.db import SessionFactory, transaction
from nexus3d.domain import Capability, SyncErrorCode
from nexus3d.domain.clock import Clock
from nexus3d.inventory.sync import (
    InvalidConnectorDataError,
    apply_sync,
    ensure_source,
    record_sync_failure,
    retire_unconfigured_sources,
)
from nexus3d.settings import Settings

log = logging.getLogger(__name__)

SYNC_TIMEOUT_SECONDS = 60.0


@dataclass(frozen=True, slots=True)
class ConfiguredSource:
    name: str
    connector: Connector


def build_sources(settings: Settings, clock: Clock) -> list[ConfiguredSource]:
    sources: list[ConfiguredSource] = []
    if settings.demo:
        scenario = load_scenario(settings.demo_scenario)
        sources.append(ConfiguredSource(name="demo", connector=MockConnector(scenario, clock)))
    return sources


def classify_error(exc: BaseException) -> SyncErrorCode:
    match exc:
        case TimeoutError():
            return SyncErrorCode.TIMEOUT
        case PermissionError():
            return SyncErrorCode.AUTH
        case ConnectionError() | OSError():
            return SyncErrorCode.UNREACHABLE
        case CapabilityNotSupportedError():
            return SyncErrorCode.UNSUPPORTED
        case InvalidConnectorDataError():
            return SyncErrorCode.INVALID_DATA
        case _:
            return SyncErrorCode.INTERNAL


async def sync_source(
    source: ConfiguredSource,
    factory: SessionFactory,
    clock: Clock,
    time_limit: float = SYNC_TIMEOUT_SECONDS,
) -> None:
    """Sync one source. Never raises: failures are logged and recorded on the source."""
    connector = source.connector
    capabilities = connector.capabilities

    def _apply() -> None:
        with transaction(factory) as session:
            now = clock.now()
            row = ensure_source(session, source.name, connector.kind, now)
            result = apply_sync(session, row, snapshot, observations, now)
            log.info("synced source %s: %s", source.name, result)

    def _fail(code: SyncErrorCode) -> None:
        with transaction(factory) as session:
            row = ensure_source(session, source.name, connector.kind, clock.now())
            record_sync_failure(row, code)

    try:
        async with asyncio.timeout(time_limit):
            snapshot = (
                await connector.sync_resources()
                if Capability.SYNC_RESOURCES in capabilities
                else None
            )
            observations = (
                await connector.get_status() if Capability.GET_STATUS in capabilities else None
            )
        await asyncio.to_thread(_apply)  # rolled back as a whole on error
    except Exception as exc:  # a failing source must not stop the others
        code = classify_error(exc)
        log.exception("sync of source %s failed (%s)", source.name, code.value)
        try:
            await asyncio.to_thread(_fail, code)
        except Exception:
            log.exception("could not record sync failure of source %s", source.name)


def retire_unconfigured(
    sources: list[ConfiguredSource], factory: SessionFactory, clock: Clock
) -> None:
    with transaction(factory) as session:
        retire_unconfigured_sources(session, [s.name for s in sources], clock.now())


async def sync_all(sources: list[ConfiguredSource], factory: SessionFactory, clock: Clock) -> None:
    for source in sources:
        await sync_source(source, factory, clock)


async def sync_forever(
    sources: list[ConfiguredSource], factory: SessionFactory, clock: Clock, interval: float
) -> None:
    while True:
        await asyncio.sleep(interval)
        await sync_all(sources, factory, clock)  # never raises, so the loop keeps running
