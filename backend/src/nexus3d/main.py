"""ASGI application entry point."""

import uvicorn
from fastapi import FastAPI

from nexus3d import __version__
from nexus3d.api import v1
from nexus3d.settings import get_settings


def create_app() -> FastAPI:
    app = FastAPI(title="Nexus3d", version=__version__)
    app.include_router(v1.router)
    return app


app = create_app()


def run() -> None:
    settings = get_settings()
    uvicorn.run("nexus3d.main:app", host=settings.host, port=settings.port)
