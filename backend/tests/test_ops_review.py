"""Findings of the independent review of the database copies and of Nexus3d watching
itself, one test each; every test failed before its fix."""

import asyncio
import os
import sqlite3
import stat
import threading
import time
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import nexus3d.backup as backup_module
import nexus3d.sources as sources_module
from nexus3d.backup import BackupError, BackupService, backup, copies, prune, restore
from nexus3d.cli import main
from nexus3d.db import SessionFactory, create_db_engine, run_migrations
from nexus3d.domain.clock import FixedClock
from nexus3d.incidents.broadcast import Broadcaster
from nexus3d.main import create_app
from nexus3d.settings import Settings, get_settings
from nexus3d.sources import ConfiguredSource, Runtime
from tests.support import make_settings, sign_in
from tests.test_backup import _database

TOKEN = "metrics-token-for-tests"


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


# --- 1: a failed copy leaves nothing, and nothing is ever readable by others ---


def test_a_failed_copy_leaves_no_part_and_parts_are_private(
    tmp_path: Path, clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = _database(tmp_path / "nexus3d.db", rows=100)
    directory = tmp_path / "backups"
    directory.mkdir(mode=0o755)
    seen: list[int] = []

    class Full(sqlite3.Connection):
        def backup(self, target: sqlite3.Connection, **kwargs: Any) -> None:
            (part,) = directory.glob("*.part")
            seen.append(_mode(part))  # while it is being written
            raise sqlite3.OperationalError("database or disk is full")

    real = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **kw: real(*a, **kw, factory=Full))
    with pytest.raises(sqlite3.OperationalError):
        backup(database, directory, clock.now())
    monkeypatch.setattr(sqlite3, "connect", real)

    assert seen == [0o600]
    assert list(directory.iterdir()) == []
    assert _mode(directory) == 0o700


def test_parts_left_by_a_crash_are_pruned(tmp_path: Path, clock: FixedClock) -> None:
    database = _database(tmp_path / "nexus3d.db")
    directory = tmp_path / "backups"
    directory.mkdir()
    (directory / "nexus3d-20260101T000000Z.part").write_bytes(b"half")
    backup(database, directory, clock.now())
    prune(directory, 7, clock.now())
    assert [p.name for p in directory.iterdir()] == ["nexus3d-20260115T120000Z.db"]


# --- 2: only a sound copy of a Nexus3d database this version knows is put back ---


@pytest.mark.parametrize("kind", ["empty", "foreign", "newer"])
def test_restore_takes_only_a_known_nexus3d_copy(
    tmp_path: Path, clock: FixedClock, kind: str
) -> None:
    database = _database(tmp_path / "nexus3d.db", rows=5)
    copy = tmp_path / f"{kind}.db"
    if kind == "empty":
        copy.write_bytes(b"")
    elif kind == "foreign":
        sqlite3.connect(copy).execute("CREATE TABLE photos (id INTEGER)").connection.commit()
    else:
        _database(copy)
        connection = sqlite3.connect(copy)
        connection.execute("UPDATE alembic_version SET version_num = '9999_newer'")
        connection.commit()
        connection.close()

    with pytest.raises(BackupError, match=r"empty|not a Nexus3d|newer release"):
        restore(copy, database, clock.now())

    assert sqlite3.connect(database).execute("SELECT count(*) FROM things").fetchone() == (5,)


# --- 3: not while the console runs ---


def test_restore_is_refused_while_the_console_runs(tmp_path: Path, clock: FixedClock) -> None:
    url = f"sqlite:///{tmp_path / 'nexus3d.db'}"
    with TestClient(create_app(make_settings(url, backup_interval_hours=24), clock)) as client:
        sign_in(client)
        ((_, first),) = copies(tmp_path / "backups")
        with pytest.raises(BackupError, match="in use"):
            restore(first, tmp_path / "nexus3d.db", clock.now())
        assert client.get("/api/v1/auth/session").json()["authenticated"] is True
    restore(first, tmp_path / "nexus3d.db", clock.now())  # once it is stopped


# --- 4: a badly named file stops nothing ---


def test_a_badly_named_file_is_ignored(
    tmp_path: Path,
    clock: FixedClock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    database = _database(tmp_path / "nexus3d.db")
    directory = tmp_path / "backups"
    directory.mkdir()
    (directory / "nexus3d-20261340T000000Z.db").write_bytes(b"not a date")
    (directory / "nexus3d-20260231T000000Z.db").write_bytes(b"no such day")
    os.symlink("/etc/hostname", directory / "nexus3d-20260101T000000Z.db")

    assert copies(directory) == []
    service = BackupService(database, directory, clock, interval_hours=24, keep=7)
    assert service.run_once() is not None

    monkeypatch.setenv("NEXUS3D_DATABASE_URL", f"sqlite:///{database}")
    monkeypatch.setenv("NEXUS3D_BACKUP_DIR", str(directory))
    get_settings.cache_clear()
    try:
        clock.set(clock.now() + timedelta(days=1))
        assert main(["backup"]) == 0
    finally:
        get_settings.cache_clear()
    assert "copied to" in capsys.readouterr().out


def test_the_copy_loop_survives_any_error(
    tmp_path: Path, clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = BackupService(tmp_path / "x.db", tmp_path / "b", clock, interval_hours=1, keep=1)
    calls: list[int] = []

    def once() -> None:
        calls.append(1)
        raise ValueError("anything")

    async def tick(waiting: Any, *_: object) -> None:
        waiting.close()  # the wait for changed settings, not awaited here
        if len(calls) >= 3:
            raise asyncio.CancelledError

    monkeypatch.setattr(service, "run_once", once)
    monkeypatch.setattr(asyncio, "wait_for", tick)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(service.run_forever())
    assert len(calls) == 3


def test_the_schedule_and_copy_now_never_copy_at_the_same_time(
    tmp_path: Path, clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Both would write the same file in the same second.
    database = _database(tmp_path / "nexus3d.db")
    service = BackupService(database, tmp_path / "b", clock, interval_hours=1, keep=3)
    inside, most = 0, 0
    guard = threading.Lock()
    real = backup_module.backup

    def slow(*args: Any) -> Path:
        nonlocal inside, most
        with guard:
            inside += 1
            most = max(most, inside)
        time.sleep(0.2)
        try:
            return real(*args)
        finally:
            with guard:
                inside -= 1

    monkeypatch.setattr(backup_module, "backup", slow)
    threads = [threading.Thread(target=service.copy_now), threading.Thread(target=service.run_once)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert most == 1 and service.last_error is None


# --- 5: a copy dated in the future stops nothing ---


def test_a_copy_from_a_wrong_clock_does_not_stop_the_copies(
    tmp_path: Path, clock: FixedClock
) -> None:
    database = _database(tmp_path / "nexus3d.db")
    directory = tmp_path / "backups"
    backup(database, directory, clock.now() + timedelta(days=365))  # clock a year ahead
    service = BackupService(database, directory, clock, interval_hours=24, keep=2)
    made = 0
    for _ in range(3):
        clock.set(clock.now() + timedelta(days=1))
        made += service.run_once() is not None
    assert made == 3
    assert all(stamp.year == 2026 for stamp, _ in copies(directory))  # the future one went first


# --- 6: a long round is no stall ---


def test_a_long_round_is_not_a_stall(
    session_factory: SessionFactory, clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    ages: list[float] = []
    runtime: Runtime

    async def slow(source: ConfiguredSource, *_: Any) -> list[Any]:
        clock.set(clock.now() + timedelta(seconds=60))  # a source that times out
        ages.append(runtime.round_age())
        return []

    monkeypatch.setattr(sources_module, "sync_source", slow)
    sources = [ConfiguredSource(f"s{i}", None) for i in range(6)]  # type: ignore[arg-type]
    runtime = Runtime(sources, session_factory, clock, Broadcaster())
    asyncio.run(runtime.refresh())
    assert max(ages) <= 60 < 300


# --- 7: metrics only for configured sources ---


@pytest.fixture
def metered(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    # The demo is not pinned here, so the console can switch it off.
    values = make_settings(database_url, metrics_token=TOKEN).model_dump(exclude={"demo"})
    settings = Settings.model_validate({k: v for k, v in values.items() if v is not None})
    with TestClient(create_app(settings, clock)) as c:
        sign_in(c)
        yield c


def test_metrics_forget_removed_sources(metered: TestClient) -> None:
    headers = {"Authorization": f"Bearer {TOKEN}"}
    assert 'source="demo"' in metered.get("/api/v1/metrics", headers=headers).text
    assert metered.put("/api/v1/settings/demo", json={"enabled": False}).status_code == 200
    assert 'source="demo"' not in metered.get("/api/v1/metrics", headers=headers).text


def test_a_migrated_console_copy_is_accepted(tmp_path: Path, clock: FixedClock) -> None:
    """The real schema passes the checks restore makes."""
    copy = tmp_path / "copy.db"
    engine = create_db_engine(f"sqlite:///{copy}")
    run_migrations(engine)
    engine.dispose()
    database = _database(tmp_path / "nexus3d.db")
    restore(copy, database, clock.now())
