"""ASGI application entry point and composition root."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI

from nexus3d import __version__
from nexus3d.api import v1
from nexus3d.api.context import AppContext
from nexus3d.api.problems import install_problem_handlers
from nexus3d.auth.service import LoginThrottle, SetupToken, has_users
from nexus3d.db import create_db_engine, create_session_factory, run_migrations
from nexus3d.diagnosis.service import DiagnosisService
from nexus3d.domain.clock import Clock, SystemClock
from nexus3d.incidents.broadcast import Broadcaster
from nexus3d.llm import LLMProvider
from nexus3d.llm.anthropic import DEFAULT_MODEL, AnthropicProvider
from nexus3d.llm.openai_compatible import OpenAICompatibleProvider
from nexus3d.settings import Settings, get_settings
from nexus3d.sources import (
    ConnectorGateway,
    Runtime,
    build_simulation,
    build_sources,
    retire_unconfigured,
)
from nexus3d.tools.builtin import BUILTIN_TOOLS
from nexus3d.tools.registry import ToolEnv, ToolRegistry

log = logging.getLogger("nexus3d")


def build_assistant(settings: Settings) -> LLMProvider | None:
    """The configured model provider, or None for rule-based reports only."""
    key = settings.llm_api_key.get_secret_value() if settings.llm_api_key else None
    timeout = min(120.0, settings.llm_max_seconds)
    if settings.llm_provider == "anthropic" and key:
        return AnthropicProvider(
            key,
            settings.llm_model or DEFAULT_MODEL,
            effort=settings.llm_effort,
            max_output_tokens=settings.llm_max_output_tokens,
            timeout_seconds=timeout,
            refusal_fallback=settings.llm_refusal_fallback,
        )
    if (
        settings.llm_provider == "openai-compatible"
        and settings.llm_base_url
        and settings.llm_model
    ):
        return OpenAICompatibleProvider(
            settings.llm_base_url,
            settings.llm_model,
            key,
            max_output_tokens=settings.llm_max_output_tokens,
            timeout_seconds=timeout,
        )
    return None


def create_app(
    settings: Settings | None = None,
    clock: Clock | None = None,
    assistant: LLMProvider | None = None,
) -> FastAPI:
    """``assistant`` replaces the provider built from the settings (tests, evaluation)."""
    settings = settings or get_settings()
    clock = clock or SystemClock()
    assistant = assistant or build_assistant(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_db_engine(settings.database_url)
        await asyncio.to_thread(run_migrations, engine)
        factory = create_session_factory(engine)
        sources = build_sources(settings, clock)
        runtime = Runtime(sources, factory, clock, Broadcaster())
        registry = ToolRegistry(ToolEnv(factory, ConnectorGateway(sources), clock))
        for tool in BUILTIN_TOOLS:
            registry.register(tool)
        diagnosis = DiagnosisService(
            factory,
            clock,
            registry,
            max_tool_calls=settings.diagnosis_max_tool_calls,
            max_seconds=settings.diagnosis_max_seconds,
            assistant=assistant,
            assistant_turns=settings.llm_max_turns,
            assistant_seconds=settings.llm_max_seconds,
        )
        if interrupted := diagnosis.recover():
            log.warning("marked %d interrupted diagnosis run(s) as failed", interrupted)
        setup_token = SetupToken(settings.setup_token)
        with factory() as session:
            if not has_users(session) and settings.setup_token is None:
                log.warning(
                    "No account exists yet. Open the console and create one with "
                    "the setup token: %s",
                    setup_token.value,
                )
        app.state.context = AppContext(
            session_factory=factory,
            clock=clock,
            capabilities={s.name: s.connector.capabilities for s in sources},
            broadcaster=runtime.broadcaster,
            simulation=build_simulation(settings, runtime),
            setup_token=setup_token,
            throttle=LoginThrottle(),
            cookie_secure=settings.cookie_secure,
            allowed_origins=frozenset(o.rstrip("/") for o in settings.allowed_origins),
            diagnosis=diagnosis,
        )
        await asyncio.to_thread(retire_unconfigured, sources, factory, clock)
        await runtime.refresh()
        task = asyncio.create_task(runtime.run_forever(settings.sync_interval_seconds))
        try:
            yield
        finally:
            task.cancel()
            await diagnosis.shutdown()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            for source in sources:
                await source.connector.close()
            engine.dispose()

    app = FastAPI(title="Nexus3d", version=__version__, lifespan=lifespan)
    install_problem_handlers(app)
    app.include_router(v1.router)
    return app


def run() -> None:
    settings = get_settings()
    uvicorn.run("nexus3d.main:app", host=settings.host, port=settings.port)


app = create_app()
