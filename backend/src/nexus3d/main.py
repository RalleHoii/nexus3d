"""ASGI application entry point and composition root."""

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI

from nexus3d import __version__
from nexus3d.api import v1
from nexus3d.api.context import AppContext
from nexus3d.api.problems import install_problem_handlers
from nexus3d.db import create_db_engine, create_session_factory, run_migrations
from nexus3d.domain.clock import Clock, SystemClock
from nexus3d.settings import Settings, get_settings
from nexus3d.sources import build_sources, retire_unconfigured, sync_all, sync_forever


def create_app(settings: Settings | None = None, clock: Clock | None = None) -> FastAPI:
    settings = settings or get_settings()
    clock = clock or SystemClock()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_db_engine(settings.database_url)
        await asyncio.to_thread(run_migrations, engine)
        factory = create_session_factory(engine)
        sources = build_sources(settings, clock)
        app.state.context = AppContext(
            session_factory=factory,
            clock=clock,
            capabilities={s.name: s.connector.capabilities for s in sources},
        )
        await asyncio.to_thread(retire_unconfigured, sources, factory, clock)
        await sync_all(sources, factory, clock)
        task = asyncio.create_task(
            sync_forever(sources, factory, clock, settings.sync_interval_seconds)
        )
        try:
            yield
        finally:
            task.cancel()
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
