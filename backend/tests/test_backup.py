"""Automatic copies of the database, and putting one back (phase 2 plan §9.2)."""

import os
import sqlite3
import threading
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from nexus3d.backup import BackupError, BackupService, backup, copies, prune, restore
from nexus3d.cli import main
from nexus3d.db import known_revisions
from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from nexus3d.settings import get_settings
from tests.support import make_settings, sign_in

HEAD = max(known_revisions())


def _database(path: Path, rows: int = 0) -> Path:
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("CREATE TABLE things (n INTEGER)")
    # Marked as a Nexus3d database at the newest schema, as restore requires.
    connection.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
    connection.execute("INSERT INTO alembic_version VALUES (?)", (HEAD,))
    connection.executemany("INSERT INTO things VALUES (?)", [(i,) for i in range(rows)])
    connection.commit()
    connection.close()
    return path


def _count(path: Path) -> int:
    connection = sqlite3.connect(path)
    try:
        return int(connection.execute("SELECT count(*) FROM things").fetchone()[0])
    finally:
        connection.close()


def test_a_copy_is_consistent_while_the_console_writes(tmp_path: Path, clock: FixedClock) -> None:
    database = _database(tmp_path / "nexus3d.db", rows=1000)
    stop = threading.Event()

    def write() -> None:
        connection = sqlite3.connect(database)
        while not stop.is_set():
            connection.execute("INSERT INTO things VALUES (1)")
            connection.commit()
        connection.close()

    writer = threading.Thread(target=write)
    writer.start()
    try:
        path = backup(database, tmp_path / "backups", clock.now())
    finally:
        stop.set()
        writer.join()

    assert path.name == "nexus3d-20260115T120000Z.db"
    assert os.stat(path).st_mode & 0o777 == 0o600
    assert _count(path) >= 1000
    assert not list((tmp_path / "backups").glob("*.part"))


def test_only_the_newest_copies_are_kept(tmp_path: Path, clock: FixedClock) -> None:
    database = _database(tmp_path / "nexus3d.db")
    directory = tmp_path / "backups"
    for day in range(5):
        backup(database, directory, clock.now() + timedelta(days=day))
    (directory / "notes.txt").write_text("not a copy")

    removed = prune(directory, 3, clock.now() + timedelta(days=4))

    assert [p.name for p in removed] == [
        "nexus3d-20260115T120000Z.db",
        "nexus3d-20260116T120000Z.db",
    ]
    assert [d.day for d, _ in copies(directory)] == [17, 18, 19]
    assert (directory / "notes.txt").exists()


def test_a_copy_is_made_when_the_newest_is_older_than_the_interval(
    tmp_path: Path, clock: FixedClock
) -> None:
    database = _database(tmp_path / "nexus3d.db")
    service = BackupService(database, tmp_path / "backups", clock, interval_hours=24, keep=2)
    assert service.run_once() is not None  # none yet
    clock.set(clock.now() + timedelta(hours=23))
    assert service.run_once() is None
    for _ in range(3):
        clock.set(clock.now() + timedelta(hours=24))
        assert service.run_once() is not None
    assert len(copies(tmp_path / "backups")) == 2


def test_a_copy_is_put_back_and_the_database_before_is_kept(
    tmp_path: Path, clock: FixedClock
) -> None:
    database = _database(tmp_path / "nexus3d.db", rows=10)
    copy = backup(database, tmp_path / "backups", clock.now())
    connection = sqlite3.connect(database)
    connection.execute("DELETE FROM things")
    connection.commit()
    connection.close()

    kept = restore(copy, database, clock.now())

    assert _count(database) == 10
    assert _count(kept) == 0
    assert not Path(f"{database}-wal").exists()


def test_a_broken_copy_is_not_put_back(tmp_path: Path, clock: FixedClock) -> None:
    database = _database(tmp_path / "nexus3d.db", rows=3)
    broken = tmp_path / "nexus3d-broken.db"
    broken.write_bytes(b"SQLite format 3\x00" + b"\xff" * 4000)
    with pytest.raises(BackupError):
        restore(broken, database, clock.now())
    assert _count(database) == 3


def test_the_console_copies_at_start_and_the_command_line_restores(
    tmp_path: Path,
    clock: FixedClock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    url = f"sqlite:///{tmp_path / 'nexus3d.db'}"
    with TestClient(create_app(make_settings(url, backup_interval_hours=24), clock)) as client:
        sign_in(client)
    (first,) = copies(tmp_path / "backups")

    monkeypatch.setenv("NEXUS3D_DATABASE_URL", url)
    get_settings.cache_clear()
    try:
        assert main(["backup"]) == 0
        assert "copied to" in capsys.readouterr().out
        assert main(["restore", str(first[1])]) == 0
        assert "restored" in capsys.readouterr().out
        assert main(["restore", str(tmp_path / "missing.db")]) == 2
    finally:
        get_settings.cache_clear()
    # The first copy was made at the start, before the account: putting it back
    # brings back the console without it.
    with TestClient(create_app(make_settings(url), clock)) as client:
        assert client.get("/api/v1/auth/session").json()["setup_required"] is True


def test_the_database_is_readable_by_nexus3d_only(tmp_path: Path) -> None:
    from nexus3d.db import create_db_engine, run_migrations

    database = tmp_path / "nexus3d.db"
    database.write_bytes(b"")
    database.chmod(0o644)  # made by an earlier version
    engine = create_db_engine(f"sqlite:///{database}")
    run_migrations(engine)
    engine.dispose()
    assert os.stat(database).st_mode & 0o777 == 0o600


def test_the_command_line_makes_private_files(monkeypatch: pytest.MonkeyPatch) -> None:
    import nexus3d.cli
    from nexus3d import main as main_module

    monkeypatch.setattr(nexus3d.cli, "main", lambda **_: 0)
    previous = os.umask(0o022)
    try:
        with pytest.raises(SystemExit):
            main_module.run()
        assert os.umask(0o022) == 0o077
    finally:
        os.umask(previous)
