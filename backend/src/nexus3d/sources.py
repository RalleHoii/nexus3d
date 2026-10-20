"""Composition root for infrastructure sources: builds connectors from settings
and keeps the inventory in sync with them."""

import asyncio
import logging
from dataclasses import dataclass

from nexus3d.connectors.base import Connector
from nexus3d.connectors.mock import MockConnector, load_scenario
from nexus3d.db import SessionFactory, transaction
from nexus3d.domain.clock import Clock
from nexus3d.inventory.sync import apply_sync, ensure_source, record_sync_failure
from nexus3d.settings import Settings

log = logging.getLogger(__name__)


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


async def sync_source(source: ConfiguredSource, factory: SessionFactory, clock: Clock) -> None:
    connector = source.connector
    try:
        snapshot = await connector.sync_resources()
        observations = await connector.get_status()
    except Exception as exc:  # a failing source must not stop the others
        log.exception("sync of source %s failed", source.name)
        error = f"{type(exc).__name__}: {exc}"

        def _fail() -> None:
            with transaction(factory) as session:
                row = ensure_source(session, source.name, connector.kind, clock.now())
                record_sync_failure(session, row, error)

        await asyncio.to_thread(_fail)
        return

    def _apply() -> None:
        with transaction(factory) as session:
            now = clock.now()
            row = ensure_source(session, source.name, connector.kind, now)
            result = apply_sync(session, row, snapshot, observations, now)
            log.info("synced source %s: %s", source.name, result)

    await asyncio.to_thread(_apply)


async def sync_all(sources: list[ConfiguredSource], factory: SessionFactory, clock: Clock) -> None:
    for source in sources:
        await sync_source(source, factory, clock)


async def sync_forever(
    sources: list[ConfiguredSource], factory: SessionFactory, clock: Clock, interval: float
) -> None:
    while True:
        await asyncio.sleep(interval)
        await sync_all(sources, factory, clock)
