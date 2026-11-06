"""Applies the effective configuration to the running application (ADR 0015).

The effective configuration is the operator's (environment variables, ``nexus.yaml``)
plus the settings made in the console, where the operator's win. When console
settings change, the sources and the AI assistant are rebuilt without a restart;
connectors whose configuration did not change are kept, so the demo keeps its
simulated faults.
"""

import asyncio
import logging
from collections.abc import Coroutine

from nexus3d.agents.hub import AgentHub
from nexus3d.api.context import LiveState, Pinned
from nexus3d.assistant import assistant_pinned, build_assistant
from nexus3d.backup import BackupService, backup_pinned, effective_backup
from nexus3d.config import AgentSourceConfig, ProxmoxSourceConfig, SourceConfig
from nexus3d.connectors.discovery import Neighbourhood
from nexus3d.db import SessionFactory
from nexus3d.diagnosis.service import DiagnosisService
from nexus3d.domain.clock import Clock
from nexus3d.domain.egress import Address, EgressGuard, Network
from nexus3d.egress import internal_networks, own_addresses, policy_of
from nexus3d.llm import Gated, LLMProvider
from nexus3d.preferences import store
from nexus3d.settings import Settings
from nexus3d.sources import (
    ConfiguredSource,
    Runtime,
    build_connector,
    build_simulation,
    declared_relations,
    demo_source,
    file_sources,
    retire_unconfigured,
    source_ttl,
    with_default_zones,
)
from nexus3d.vault import Vault

log = logging.getLogger(__name__)

DRAIN_SECONDS = 360.0
"""How long a removed connector stays open for calls already in flight: longer than an
investigation can run (90 s rule-based plus 240 s assistant stage)."""


def pinned(settings: Settings) -> Pinned:
    return Pinned(
        demo="demo" in settings.model_fields_set,
        assistant=assistant_pinned(settings),
        proxy=settings.forwarded_allow_ips is not None,
        file_sources=tuple(file_sources(settings)),
        require_2fa=settings.require_2fa_admins,
        backup=backup_pinned(settings),
        ai="ai_enabled" in settings.model_fields_set,
        egress_lan=settings.egress_lan is not None,
        egress_loopback=settings.egress_loopback is not None,
        agent_url=settings.agent_url,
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
        vault: Vault,
        *,
        assistant: LLMProvider | None = None,
        agents: AgentHub | None = None,
        backups: BackupService | None = None,
        guard: EgressGuard | None = None,
    ) -> None:
        """``assistant`` replaces the configured provider (tests, evaluation)."""
        self._agents = agents
        self.neighbourhood = Neighbourhood()
        """What the agents found around their hosts (ADR 0027), kept across rebuilds."""
        self._backups = backups
        self._settings = settings
        self._clock = clock
        self._factory = factory
        self._runtime = runtime
        self._diagnosis = diagnosis
        self._live = live
        self._vault = vault
        self._assistant_override = assistant
        self.pinned = pinned(settings)
        self._built: dict[str, tuple[str, ConfiguredSource]] = {}
        """Source name -> (configuration fingerprint, source)."""
        self._lock = asyncio.Lock()
        self._tasks: set[asyncio.Task[object]] = set()
        self._draining: list[ConfiguredSource] = []
        self.guard = guard or EgressGuard()
        """Where checks, alert channels and the AI may connect (finding 1 of
        2026-11-05); its policy is replaced in place when the settings change."""
        self._itself: tuple[tuple[Network, ...], frozenset[Address]] | None = None

    def _find_itself(self) -> tuple[tuple[Network, ...], frozenset[Address]]:
        return internal_networks(), own_addresses(self._settings)

    def _load(self) -> tuple[store.Preferences, str | None]:
        with self._factory() as session:
            return store.load(session), store.api_key(session, self._vault)

    def _tokens(
        self, sources: list[ProxmoxSourceConfig]
    ) -> dict[str, tuple[str | None, str | None]]:
        """Token secrets of the sources that use one, only for the configuration they
        were entered for, with a version of each (ADR 0031)."""
        with self._factory() as session:
            return {
                s.name: (
                    store.source_token(session, self._vault, s),
                    store.source_token_version(session, s.name),
                )
                for s in sources
            }

    async def apply(self, *, refresh: bool = True) -> None:
        """Rebuild from the stored settings; with ``refresh``, sync in the background."""
        async with self._lock:
            preferences, api_key = await asyncio.to_thread(self._load)
            if self._itself is None:
                self._itself = await asyncio.to_thread(self._find_itself)
            internal, own = self._itself
            self.guard.policy = policy_of(preferences.egress, self._settings, internal, own)
            demo = (
                self._settings.demo
                if self.pinned.demo or preferences.demo is None
                else preferences.demo
            )
            wanted: list[tuple[str, str, SourceConfig | None]] = []
            if demo:
                wanted.append(("demo", f"demo:{self._settings.demo_scenario}", None))
            taken = {"demo"} | {s.name for s in self.pinned.file_sources}
            for config in preferences.sources:
                if config.name in taken:
                    log.warning("console source %s clashes with nexus.yaml; skipped", config.name)
            console = [c for c in preferences.sources if c.name not in taken]
            # Zones by default (the source's name, or the zone of what it runs on) are part
            # of what is built, so a change of either builds the source again.
            effective = with_default_zones([*self.pinned.file_sources, *console])
            files = {c.name for c in self.pinned.file_sources}
            for config in effective:
                origin = "file:" if config.name in files else "console:"
                wanted.append((config.name, origin + config.model_dump_json(), config))

            tokens = await asyncio.to_thread(
                self._tokens, [c for _, _, c in wanted if isinstance(c, ProxmoxSourceConfig)]
            )
            # A new token builds the source again; the fingerprint holds only its version.
            wanted = [(n, f"{f}:{tokens[n][1]}" if n in tokens else f, c) for n, f, c in wanted]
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
                    source = ConfiguredSource(
                        name,
                        build_connector(
                            spec,
                            self._clock,
                            ttl,
                            self._agents,
                            self.neighbourhood,
                            secret=tokens.get(name, (None, None))[0],
                            guard=self.guard,
                        ),
                    )
                sources.append(source)
                built[name] = (fingerprint, source)
            kept = {id(s) for _, s in built.values()}
            dropped = [s for _, s in self._built.values() if id(s) not in kept]
            self._built = built

            self._runtime.replace_sources(sources)
            if self._agents is not None:
                agents = frozenset(n for n, _, c in wanted if isinstance(c, AgentSourceConfig))
                gone = self._agents.configured - agents
                self._agents.configured = agents
                self.neighbourhood.keep(agents)
                for name in gone:
                    await self._agents.disconnect(name)
            self._runtime.declared = declared_relations(
                [
                    *self.pinned.file_sources,
                    *(c for c in preferences.sources if c.name not in taken),
                ]
            )
            self._live.capabilities = {s.name: s.connector.capabilities for s in sources}
            self._live.simulation = build_simulation(self._settings, self._runtime)
            self._live.demo = demo
            self._live.behind_proxy = self.pinned.proxy or preferences.behind_proxy
            if self._backups is not None and (
                plan := effective_backup(
                    self._settings,
                    preferences.backup,
                    preferences.backup.directory,
                    self.pinned.backup,
                )
            ):
                self._backups.configure(*plan)
            ai = self._settings.ai_enabled if self.pinned.ai else preferences.ai_enabled
            self._live.ai_enabled = ai
            # Off: no provider at all, so nothing can reach one (ADR 0026).
            provider = self._assistant_override or build_assistant(
                self._settings, preferences.assistant, api_key, self.guard
            )
            # Off: no provider for new work, and work already running stops before its
            # next request to the old one.
            self._diagnosis.set_assistant(
                Gated(provider, lambda: self._live.ai_enabled) if ai and provider else None
            )
            for source in dropped:
                # A running investigation may still be reading through it.
                self._draining.append(source)
                self._spawn(self._close_later(source))
            await asyncio.to_thread(retire_unconfigured, sources, self._factory, self._clock)
        if refresh:
            self._spawn(self._runtime.refresh())

    def _spawn(self, work: Coroutine[object, object, object]) -> None:
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _close_later(self, source: ConfiguredSource) -> None:
        await asyncio.sleep(DRAIN_SECONDS)
        self._draining.remove(source)
        await source.connector.close()

    async def close(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        for source in [*self._draining, *(s for _, s in self._built.values())]:
            await source.connector.close()
