"""ASGI application entry point and composition root."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import ClassVar

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from nexus3d import __version__
from nexus3d.api import v1
from nexus3d.api.context import AppContext
from nexus3d.api.problems import install_problem_handlers
from nexus3d.assistant import build_assistant
from nexus3d.auth.service import LoginThrottle, SetupToken, has_users
from nexus3d.db import create_db_engine, create_session_factory, run_migrations
from nexus3d.diagnosis.service import DiagnosisService
from nexus3d.domain.clock import Clock, SystemClock
from nexus3d.incidents.broadcast import Broadcaster
from nexus3d.llm import LLMProvider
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
    app.add_middleware(SecurityHeaders)
    if settings.web_dir is not None:

        @app.api_route("/api/{rest:path}", include_in_schema=False)
        def unknown_api_path(rest: str) -> None:
            raise HTTPException(404, "Not found")  # problem+json, not the console's 404

        # After the API routes: everything else is the single-page console.
        app.mount("/", StaticFiles(directory=settings.web_dir, html=True), name="web")
    return app


# Scripts only from this origin; styles also inline (the 3D label overlay positions
# labels with style attributes); data URIs for fonts and images.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


class SecurityHeaders:
    """Pure ASGI middleware (streams such as SSE pass through untouched)."""

    HEADERS: ClassVar[list[tuple[bytes, bytes]]] = [
        (b"x-content-type-options", b"nosniff"),
        (b"referrer-policy", b"no-referrer"),
        (b"x-frame-options", b"DENY"),
        (b"content-security-policy", CONTENT_SECURITY_POLICY.encode()),
    ]

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                present = {k.lower() for k, _ in message.get("headers", [])}
                message["headers"] = [
                    *message.get("headers", []),
                    *((k, v) for k, v in self.HEADERS if k not in present),
                ]
            await send(message)

        await self.app(scope, receive, with_headers)


def run() -> None:
    settings = get_settings()
    proxied = settings.forwarded_allow_ips is not None
    uvicorn.run(
        "nexus3d.main:app",
        host=settings.host,
        port=settings.port,
        proxy_headers=proxied,
        forwarded_allow_ips=settings.forwarded_allow_ips if proxied else None,
    )


app = create_app()
