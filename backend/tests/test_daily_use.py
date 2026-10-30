"""Daily use (product review of 2026-10-24): what a person needs to see at a glance."""

import sqlite3
import uuid
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import event as sa_event

from nexus3d import db
from nexus3d.backup import BackupError, NewerDatabaseError, before_upgrade, copies, copy_and_prune
from nexus3d.cli import main
from nexus3d.db import create_db_engine, run_migrations
from nexus3d.domain import EventKind, IncidentState, MemberRole, Status
from nexus3d.domain.clock import FixedClock
from nexus3d.incidents.models import EventRow, IncidentMemberRow, IncidentRow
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


def test_a_scoped_page_of_events_takes_few_queries(client: TestClient, clock: FixedClock) -> None:
    """Review: each scanned event ran its own queries, up to 10,000 for one page."""
    redis = _id(client, "redis")
    context = client.app.state.context  # type: ignore[attr-defined]
    with context.session_factory() as session:
        outage = IncidentRow(title="vps outage", state=IncidentState.OPEN, severity=Status.DOWN,
                             simulated=False, opened_at=clock.now(), updated_at=clock.now(),
                             resolved_at=None)  # fmt: skip
        session.add(outage)
        session.flush()
        session.add(
            IncidentMemberRow(incident_id=outage.id, resource_id=uuid.UUID(redis),
                              role=MemberRole.SUSPECTED_ORIGIN, status=Status.DOWN,
                              joined_at=clock.now())
        )  # fmt: skip
        for i in range(1000):  # all outside her area, in an incident there
            session.add(
                EventRow(at=clock.now() + timedelta(seconds=i), kind=EventKind.STATUS_CHANGED,
                         resource_id=uuid.UUID(redis), incident_id=outage.id,
                         from_status=Status.HEALTHY, to_status=Status.DOWN, simulated=False)
            )  # fmt: skip
        session.commit()
        engine = session.get_bind()
    home = _group(client, "home", ["homeserver"])
    _member(client, "vera", "viewer", [home])
    _as(client, "vera")
    statements: list[str] = []

    def count(*args: object) -> None:
        statements.append(str(args[2]))

    sa_event.listen(engine, "before_cursor_execute", count)
    try:
        response = client.get("/api/v1/events?limit=100")
    finally:
        sa_event.remove(engine, "before_cursor_execute", count)
    assert response.status_code == 200
    assert all(e["resource_name"] != "redis" for e in response.json()["items"])
    assert len(statements) < 60, len(statements)


def test_a_scoped_user_sees_their_incidents_when_other_zones_are_busy(
    client: TestClient, clock: FixedClock
) -> None:
    """Review: the scope-before-limit change for incidents had no test."""
    postgres, redis = _id(client, "postgres"), _id(client, "redis")
    context = client.app.state.context  # type: ignore[attr-defined]
    with context.session_factory() as session:

        def incident(resource: str, title: str, at: datetime) -> None:
            row = IncidentRow(title=title, state=IncidentState.OPEN, severity=Status.DOWN,
                              simulated=False, opened_at=at, updated_at=at,
                              resolved_at=None)  # fmt: skip
            session.add(row)
            session.flush()
            session.add(
                IncidentMemberRow(incident_id=row.id, resource_id=uuid.UUID(resource),
                                  role=MemberRole.SUSPECTED_ORIGIN, status=Status.DOWN,
                                  joined_at=at)
            )  # fmt: skip

        incident(postgres, "home outage", clock.now())
        for i in range(60):  # newer, outside her area
            incident(redis, f"vps outage {i}", clock.now() + timedelta(minutes=i + 1))
        session.commit()
    home = _group(client, "home", ["homeserver"])
    _member(client, "vera", "viewer", [home])
    _as(client, "vera")
    titles = [i["title"] for i in client.get("/api/v1/incidents?limit=50").json()]
    assert "home outage" in titles
    assert not any(t.startswith("vps outage") for t in titles)


def test_an_upgrade_copy_survives_odd_paths_and_a_copy_of_the_same_second(
    tmp_path: Path, clock: FixedClock
) -> None:
    """Review: a "#" in the path skipped the copy silently; a rotating copy made in the
    same second was overwritten and renamed away."""
    folder = tmp_path / "data#1"
    folder.mkdir()
    url = _old_database(folder / "nexus3d.db")
    rotating = copy_and_prune(folder / "nexus3d.db", folder / "backups", 7, clock)
    copy = before_upgrade(url, None, clock.now())
    assert copy is not None and copy.exists()
    assert rotating.exists()
    assert [p for _, p in copies(folder / "backups")] == [rotating]
    (tmp_path / "junk.db").write_bytes(b"not a database at all" * 100)
    with pytest.raises(BackupError, match="not a readable database"):
        before_upgrade(f"sqlite:///{tmp_path / 'junk.db'}", None, clock.now())


def test_an_upgrade_without_a_copy_is_refused_with_the_reason(
    tmp_path: Path, clock: FixedClock, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    """Review: a copy that could not be made crashed the start and the commands with a
    traceback."""
    url = _old_database(tmp_path / "nexus3d.db")
    blocked = tmp_path / "not-a-folder"
    blocked.write_text("x")
    with pytest.raises(BackupError, match="No copy of the database could be made"):
        before_upgrade(url, blocked, clock.now())
    with sqlite3.connect(tmp_path / "nexus3d.db") as check:  # not changed
        assert check.execute("SELECT version_num FROM alembic_version").fetchone() == ("0019",)
    monkeypatch.setenv("NEXUS3D_DATABASE_URL", url)
    monkeypatch.setenv("NEXUS3D_BACKUP_DIR", str(blocked))
    get_settings.cache_clear()
    try:
        assert main(["export"]) == 2
        assert "NEXUS3D_BACKUP_DIR" in capsys.readouterr().err
    finally:
        get_settings.cache_clear()


def _old_database(path: Path) -> str:
    url = f"sqlite:///{path}"
    engine = create_db_engine(url)
    config = db._alembic()
    with db.migration_connection(engine) as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0019")
    engine.dispose()
    return url


def test_an_incident_shows_how_its_members_went(client: TestClient, clock: FixedClock) -> None:
    """Product review: the incident's details told when it opened and closed, not what
    its members did in between."""
    assert client.put("/api/v1/simulation/faults/database-outage").status_code == 200
    incident = next(
        i for i in client.get("/api/v1/incidents?state=open").json() if "postgres" in i["title"]
    )
    detail = client.get(f"/api/v1/incidents/{incident['id']}").json()
    changes = [e for e in detail["events"] if e["kind"] == "status_changed"]
    assert any(e["resource_name"] == "postgres" for e in changes)
    assert [e["id"] for e in detail["events"]] == sorted(e["id"] for e in detail["events"])
