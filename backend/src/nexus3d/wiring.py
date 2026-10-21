"""Applies the effective configuration to the running application (ADR 0015).

The effective configuration is the operator's (environment variables, ``nexus.yaml``)
plus the settings made in the console, where the operator's win. When console
settings change, the sources and the AI assistant are rebuilt without a restart;
connectors whose configuration did not change are kept, so the demo keeps its
simulated faults.
"""

import asyncio
import logging

from nexus3d.api.context import LiveState, Pinned
from nexus3d.assistant import assistant_pinned, build_assistant
from nexus3d.config import SourceConfig
from nexus3d.db import SessionFactory
from nexus3d.diagnosis.service import DiagnosisService
from nexus3d.domain.clock import Clock
from nexus3d.llm import LLMProvider
from nexus3d.preferences import store
from nexus3d.settings import Settings
from nexus3d.sources import (
    ConfiguredSource,
    Runtime,
    build_connector,
    build_simulation,
    demo_source,
    file_sources,
    retire_unconfigured,
    source_ttl,
)

log = logging.getLogger(__name__)


def pinned(settings: Settings) -> Pinned:
    return Pinned(
        demo="demo" in settings.model_fields_set,
        assistant=assistant_pinned(settings),
        proxy=settings.forwarded_allow_ips is not None,
        file_sources=tuple(file_sources(settings)),
    )


class Wiring:
    def __init__(
        self,
        settings: Settings,
        clock: Clock,
        factory: SessionFactory,
        runtime: Runtime,
        diagnosis: DiagnosisService,
        live: LiveState,
        *,
        assistant: LLMProvider | None = None,
    ) -> None:
        """``assistant`` replaces the configured provider (tests, evaluation)."""
        self._settings = settings
        self._clock = clock
        self._factory = factory
        self._runtime = runtime
        self._diagnosis = diagnosis
        self._live = live
        self._assistant_override = assistant
        self.pinned = pinned(settings)
        self._built: dict[str, tuple[str, ConfiguredSource]] = {}
        """Source name -> (configuration fingerprint, source)."""
        self._lock = asyncio.Lock()
        self._refreshes: set[asyncio.Task[bool]] = set()

    def _load(self) -> tuple[store.Preferences, str | None]:
        with self._factory() as session:
            return store.load(session), store.api_key(session)

    async def apply(self, *, refresh: bool = True) -> None:
        """Rebuild from the stored settings; with ``refresh``, sync in the background."""
        async with self._lock:
            preferences, api_key = await asyncio.to_thread(self._load)
            demo = (
                self._settings.demo
                if self.pinned.demo or preferences.demo is None
                else preferences.demo
            )
            wanted: list[tuple[str, str, SourceConfig | None]] = []
            if demo:
                wanted.append(("demo", f"demo:{self._settings.demo_scenario}", None))
            taken = {"demo"} | {s.name for s in self.pinned.file_sources}
            for config in self.pinned.file_sources:
                wanted.append((config.name, "file:" + config.model_dump_json(), config))
            for config in preferences.sources:
                if config.name in taken:
                    log.warning("console source %s clashes with nexus.yaml; skipped", config.name)
                    continue
                wanted.append((config.name, "console:" + config.model_dump_json(), config))

            ttl = source_ttl(self._settings)
            sources: list[ConfiguredSource] = []
            built: dict[str, tuple[str, ConfiguredSource]] = {}
            for name, fingerprint, spec in wanted:
                previous = self._built.get(name)
                if previous is not None and previous[0] == fingerprint:
                    source = previous[1]
                elif spec is None:
                    source = demo_source(self._settings, self._clock)
                else:
                    source = ConfiguredSource(name, build_connector(spec, self._clock, ttl))
                sources.append(source)
                built[name] = (fingerprint, source)
            kept = {id(s) for _, s in built.values()}
            dropped = [s for _, s in self._built.values() if id(s) not in kept]
            self._built = built

            await self._runtime.replace_sources(sources)
            self._live.capabilities = {s.name: s.connector.capabilities for s in sources}
            self._live.simulation = build_simulation(self._settings, self._runtime)
            self._live.demo = demo
            self._live.behind_proxy = self.pinned.proxy or preferences.behind_proxy
            self._diagnosis.set_assistant(
                self._assistant_override
                or build_assistant(self._settings, preferences.assistant, api_key)
            )
            for source in dropped:
                await source.connector.close()
            await asyncio.to_thread(retire_unconfigured, sources, self._factory, self._clock)
        if refresh:
            task = asyncio.create_task(self._runtime.refresh())
            self._refreshes.add(task)
            task.add_done_callback(self._refreshes.discard)

    async def close(self) -> None:
        for task in self._refreshes:
            task.cancel()
        await asyncio.gather(*self._refreshes, return_exceptions=True)
        for _, source in self._built.values():
            await source.connector.close()
