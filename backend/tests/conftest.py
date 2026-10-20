from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from nexus3d.db import SessionFactory, create_db_engine, create_session_factory, run_migrations
from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from tests.support import START, make_settings, sign_in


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
def anon_client(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    with TestClient(create_app(make_settings(database_url), clock)) as test_client:
        yield test_client


@pytest.fixture
def client(anon_client: TestClient) -> TestClient:
    sign_in(anon_client)
    return anon_client
