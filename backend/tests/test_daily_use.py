"""Daily use (product review of 2026-10-24): what a person needs to see at a glance."""

import sqlite3
import uuid
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import pytest
from alembic import command
from fastapi.testclient import TestClient

from nexus3d import db
from nexus3d.backup import NewerDatabaseError, before_upgrade, copies
from nexus3d.cli import main
from nexus3d.db import create_db_engine, run_migrations
from nexus3d.domain import EventKind, Status
from nexus3d.domain.clock import FixedClock
from nexus3d.incidents.models import EventRow
from nexus3d.main import create_app
from nexus3d.settings import get_settings
from tests.support import make_settings, sign_in
from tests.test_access import _as, _group, _member


@pytest.fixture
def client(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    with TestClient(create_app(make_settings(database_url), clock)) as c:
        sign_in(c)
        yield c


def _id(client: TestClient, name: str) -> str:
    found: str = next(
        r["id"] for r in client.get("/api/v1/topology").json()["resources"] if r["name"] == name
    )
    return found


def test_a_scoped_user_sees_their_events_when_other_zones_are_busy(
    client: TestClient, clock: FixedClock
) -> None:
    """The newest 100 events were taken first and filtered after: a busy zone elsewhere
    left a scoped user with "No events yet"."""
    postgres, redis = _id(client, "postgres"), _id(client, "redis")
    context = client.app.state.context  # type: ignore[attr-defined]
    with context.session_factory() as session:
        session.add(
            EventRow(at=clock.now(), kind=EventKind.STATUS_CHANGED, resource_id=uuid.UUID(postgres),
                     from_status=Status.HEALTHY, to_status=Status.DEGRADED, simulated=False)
        )  # fmt: skip
        for i in range(150):  # app-vps, outside her area, all newer
            session.add(
                EventRow(at=clock.now() + timedelta(seconds=i + 1), kind=EventKind.STATUS_CHANGED,
                         resource_id=uuid.UUID(redis), from_status=Status.HEALTHY,
                         to_status=Status.DOWN, simulated=False)
            )  # fmt: skip
        session.commit()
    home = _group(client, "home", ["homeserver"])
    _member(client, "vera", "viewer", [home])
    _as(client, "vera")
    items = client.get("/api/v1/events?limit=100").json()["items"]
    assert [e["resource_name"] for e in items if e["kind"] == "status_changed"][:1] == ["postgres"]
    assert all(e["resource_name"] != "redis" for e in items)


def test_a_failing_resource_says_since_when(client: TestClient, clock: FixedClock) -> None:
    clock.set(clock.now() + timedelta(minutes=5))
    assert client.put("/api/v1/simulation/faults/database-outage").status_code == 200
    resources = {r["name"]: r for r in client.get("/api/v1/topology").json()["resources"]}
    assert resources["postgres"]["failing_since"] == clock.now().isoformat().replace("+00:00", "Z")
    assert resources["redis"]["failing_since"] is None
    detail = client.get(f"/api/v1/resources/{resources['postgres']['id']}").json()
    assert detail["failing_since"] is not None


def test_an_upgrade_copies_the_database_first(tmp_path: Path, clock: FixedClock) -> None:
    """Migrations ran without a copy; a database from a newer release crashed the start
    with a traceback."""
    url = f"sqlite:///{tmp_path / 'nexus3d.db'}"
    engine = create_db_engine(url)
    config = db._alembic()
    with db.migration_connection(engine) as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0019")  # as an older release left it
    engine.dispose()
    copy = before_upgrade(url, None, clock.now())
    assert copy is not None and copy.name.startswith("nexus3d-before-upgrade-0019-")
    with sqlite3.connect(copy) as check:
        assert check.execute("SELECT version_num FROM alembic_version").fetchone() == ("0019",)
    assert copies(copy.parent) == []  # not one of the rotating copies: never pruned
    engine = create_db_engine(url)
    run_migrations(engine)
    engine.dispose()
    assert before_upgrade(url, None, clock.now()) is None  # current: nothing to do
    with sqlite3.connect(tmp_path / "nexus3d.db") as newer:
        newer.execute("UPDATE alembic_version SET version_num = '9999'")
    with pytest.raises(NewerDatabaseError, match="newer Nexus3d"):
        before_upgrade(url, None, clock.now())
    assert before_upgrade(f"sqlite:///{tmp_path / 'new.db'}", None, clock.now()) is None


def test_a_command_copies_the_database_before_upgrading_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The command line migrated without the copy the server makes."""
    url = f"sqlite:///{tmp_path / 'nexus3d.db'}"
    engine = create_db_engine(url)
    config = db._alembic()
    with db.migration_connection(engine) as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0019")
    engine.dispose()
    monkeypatch.setenv("NEXUS3D_DATABASE_URL", url)
    get_settings.cache_clear()
    try:
        assert main(["export"]) == 0
        assert "before changing its schema" in capsys.readouterr().err
        assert len(list((tmp_path / "backups").glob("nexus3d-before-upgrade-0019-*.db"))) == 1
        with sqlite3.connect(tmp_path / "nexus3d.db") as newer:
            newer.execute("UPDATE alembic_version SET version_num = '9999'")
        assert main(["export"]) == 2
        assert "newer Nexus3d" in capsys.readouterr().err
    finally:
        get_settings.cache_clear()
