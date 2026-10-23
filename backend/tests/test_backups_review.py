"""Findings of the independent review of the database copies set in the console; each
test fails without its fix."""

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
import nexus3d.cli as cli
from nexus3d.backup import BackupService
from nexus3d.domain.clock import FixedClock
from nexus3d.main import create_app
from nexus3d.preferences.portable import export_text, plan_import, read_document
from nexus3d.preferences.store import BackupPreference, Preferences
from nexus3d.settings import get_settings
from tests.support import sign_in
from tests.test_backup import _database
from tests.test_backups_api import _settings


@pytest.fixture
def client(database_url: str, clock: FixedClock) -> Iterator[TestClient]:
    with TestClient(create_app(_settings(database_url), clock)) as c:
        sign_in(c)
        yield c


def _copies(client: TestClient) -> list[dict[str, Any]]:
    copies: list[dict[str, Any]] = client.get("/api/v1/backups").json()["copies"]
    return copies


# --- 1 (high): `nexus3d backup` follows the console's folder and number kept ---


def test_the_command_line_copy_keeps_as_many_as_the_console_says(
    client: TestClient, database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = {"interval_hours": 24, "keep": 30, "directory": None}
    assert client.put("/api/v1/backups/settings", json=body).status_code == 200
    clock = client.app.state.context.clock  # type: ignore[attr-defined]
    for _ in range(10):
        assert client.post("/api/v1/backups").status_code == 201
        clock.set(clock.now() + timedelta(hours=1))
    monkeypatch.setattr(cli, "get_settings", lambda: _settings(database_url))
    assert cli.main(["backup"]) == 0
    assert len(_copies(client)) == 11  # not pruned to the environment's seven


def test_the_command_line_copy_goes_to_the_console_folder(
    client: TestClient, database_url: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    nas = tmp_path / "nas"
    body = {"interval_hours": 0, "keep": 7, "directory": str(nas)}
    assert client.put("/api/v1/backups/settings", json=body).status_code == 200
    monkeypatch.setattr(cli, "get_settings", lambda: _settings(database_url))
    assert cli.main(["backup"]) == 0
    assert list(nas.glob("nexus3d-*.db"))


# --- 2 (medium): an existing folder keeps its permissions ---


def test_an_existing_shared_folder_keeps_its_permissions(
    client: TestClient, tmp_path: Path
) -> None:
    shared = tmp_path / "shared"
    shared.mkdir()
    os.chmod(shared, 0o2775)  # noqa: S103 - a group share or a NAS mount
    body = {"interval_hours": 24, "keep": 7, "directory": str(shared)}
    assert client.put("/api/v1/backups/settings", json=body).status_code == 200
    assert client.post("/api/v1/backups").status_code == 201
    assert stat.S_IMODE(shared.stat().st_mode) == 0o2775
    (copy,) = shared.glob("nexus3d-*.db")
    assert stat.S_IMODE(copy.stat().st_mode) == 0o600


# --- 3 (medium): a database error during Copy now is a clean answer, and audited ---


def test_a_full_disk_during_copy_now_is_said_and_audited(
    database_url: str, clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(*_: Any) -> Path:
        raise sqlite3.OperationalError("database or disk is full")

    app = create_app(_settings(database_url), clock)
    with TestClient(app, raise_server_exceptions=False) as client:
        sign_in(client)
        full_error = sqlite3.OperationalError("database or disk is full")
        full_error.sqlite_errorcode = sqlite3.SQLITE_FULL

        def fails(*_: Any) -> Path:
            raise full_error

        monkeypatch.setattr(backup_module, "backup", fails)
        response = client.post("/api/v1/backups")
        assert response.status_code == 409 and "no space left" in response.text
        entries = client.get("/api/v1/audit").json()["items"]
        failed = [e for e in entries if e["detail"].startswith("database copy failed")]
        assert failed and failed[0]["outcome"] == "failed"

        monkeypatch.setattr(backup_module, "backup", full)  # no error code: still clean
        assert client.post("/api/v1/backups").status_code == 409


# --- 4 (low): a folder that names a file, or a stale probe, is handled ---


def test_a_folder_that_is_a_file_is_refused(client: TestClient, tmp_path: Path) -> None:
    afile = tmp_path / "afile"
    afile.write_text("x")
    body = {"interval_hours": 24, "keep": 7, "directory": str(afile)}
    response = client.put("/api/v1/backups/settings", json=body)
    assert response.status_code == 422 and "not a folder" in response.text


def test_a_stale_probe_does_not_skip_the_check(tmp_path: Path) -> None:
    folder = tmp_path / "copies"
    folder.mkdir()
    (folder / ".nexus3d-write-test").mkdir()  # left behind, even as a folder
    assert backup_module.usable_directory(folder) == folder
    assert {p.name for p in folder.iterdir()} == {".nexus3d-write-test"}


# --- 5 (low): a change while a copy runs is not lost; one folder per copy ---


def test_a_change_while_a_copy_runs_wakes_the_loop(
    tmp_path: Path, clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = BackupService(tmp_path / "x.db", tmp_path / "a", clock, interval_hours=0, keep=3)
    runs: list[Path] = []

    async def scenario() -> None:
        loop = asyncio.get_running_loop()

        def once() -> None:
            runs.append(service.directory)
            if len(runs) == 1:
                loop.call_soon_threadsafe(service.configure, tmp_path / "b", 24, 3)
                time.sleep(0.2)  # the change lands while this copy runs

        monkeypatch.setattr(service, "run_once", once)
        task = asyncio.create_task(service.run_forever())
        for _ in range(50):
            await asyncio.sleep(0.05)
            if len(runs) >= 2:
                break
        task.cancel()

    asyncio.run(scenario())
    assert runs[:2] == [tmp_path / "a", tmp_path / "b"]


def test_a_copy_prunes_the_folder_it_wrote_to(
    tmp_path: Path, clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = _database(tmp_path / "nexus3d.db")
    service = BackupService(database, tmp_path / "a", clock, interval_hours=24, keep=1)
    real = backup_module.backup
    real(database, tmp_path / "a", clock.now() - timedelta(days=1))  # an older copy

    def then_changed(*args: Any) -> Path:
        path = real(*args)
        service.configure(tmp_path / "b", 24, 1)  # changed between copy and prune
        return path

    monkeypatch.setattr(backup_module, "backup", then_changed)
    path = service.copy_now()
    assert list((tmp_path / "a").glob("nexus3d-*.db")) == [path]  # the older one pruned


# --- 7 (low): a folder that cannot be listed is refused; the panel still answers ---


def test_a_folder_that_cannot_be_listed_is_refused_and_shown(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unlisted(directory: Path) -> list[Any]:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(backup_module, "copies", unlisted)
    body = {"interval_hours": 24, "keep": 7, "directory": str(tmp_path / "drop")}
    response = client.put("/api/v1/backups/settings", json=body)
    assert response.status_code == 422 and "cannot be written" in response.text

    import nexus3d.api.v1.backups as api  # the panel, with such a folder set by env

    monkeypatch.setattr(api, "copies", unlisted)
    response = client.get("/api/v1/backups")
    assert response.status_code == 200 and response.json()["copies"] == []


# --- 8 (low): intervals the loop can keep; "off" said the same everywhere ---


def test_an_interval_under_an_hour_is_refused(client: TestClient) -> None:
    body = {"interval_hours": 0.25, "keep": 7, "directory": None}
    response = client.put("/api/v1/backups/settings", json=body)
    assert response.status_code == 422 and "at least 1 hour" in response.text
    with pytest.raises(ValueError, match="at least 1 hour"):
        BackupPreference(interval_hours=0.001)


def test_an_import_that_switches_copies_off_says_off() -> None:
    current = Preferences()
    text = export_text(
        current.model_copy(update={"backup": BackupPreference(interval_hours=0, keep=7)})
    )
    plan = plan_import(current, read_document(text), "merge", reserved=set())
    assert any("→ off, keep 7" in line for line in plan.settings), plan.settings


def test_one_copy_at_a_time_also_across_processes(tmp_path: Path, clock: FixedClock) -> None:
    # `nexus3d backup` and the console: one must not prune the other's part. The lock
    # is a file lock, so a second open of it (another process) waits too.
    database = _database(tmp_path / "nexus3d.db")
    directory = tmp_path / "backups"
    lock = database.with_name("nexus3d.db.copy-lock")
    done = threading.Event()
    with backup_module._one_copy_at_a_time(database):
        assert stat.S_IMODE(lock.stat().st_mode) == 0o600

        def copy() -> None:
            backup_module.copy_and_prune(database, directory, 3, clock)
            done.set()

        worker = threading.Thread(target=copy)
        worker.start()
        assert not done.wait(0.3)  # waits for the other copy
    worker.join(5)
    assert done.is_set() and len(list(directory.glob("nexus3d-*.db"))) == 1


def test_the_command_line_copy_does_not_migrate_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A copy is what one makes before an upgrade: it must be of the database as it was.
    database = _database(tmp_path / "nexus3d.db")  # marked at the newest revision
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE alembic_version SET version_num = 'older'")
    connection.close()
    monkeypatch.setenv("NEXUS3D_DATABASE_URL", f"sqlite:///{database}")
    get_settings.cache_clear()
    try:
        assert cli.main(["backup"]) == 0
    finally:
        get_settings.cache_clear()
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchall() == [
            ("older",)
        ]
        tables = {r[0] for r in connection.execute("SELECT name FROM sqlite_master")}
    connection.close()
    assert "app_settings" not in tables
