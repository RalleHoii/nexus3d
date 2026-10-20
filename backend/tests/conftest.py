from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from nexus3d.db import SessionFactory, create_db_engine, create_session_factory, run_migrations
from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from nexus3d.settings import Settings

START = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(START)


@pytest.fixture
def database_url(tmp_path: Path) -> str:
    return f"sqlite:///{tmp_path / 'nexus3d.db'}"


@pytest.fixture
def session_factory(database_url: str) -> Iterator[SessionFactory]:
    engine = create_db_engine(database_url)
    run_migrations(engine)
    yield create_session_factory(engine)
    engine.dispose()


@pytest.fixture
def client(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    settings = Settings(database_url=database_url, demo=True, sync_interval_seconds=3600)
    with TestClient(create_app(settings, clock)) as test_client:
        yield test_client
