"""Automatic copies of the SQLite database (phase 2 plan §9.2).

A copy is made with SQLite's online backup API, so it is consistent while the console
runs and writes, then checked (``PRAGMA integrity_check``) before it gets its final
name. Copies go to ``backups/`` next to the database (0600), the newest ``keep`` stay.

The secret key (ADR 0022) is deliberately not part of a copy: whoever has a copy and the
key reads every sealed secret. Keep the key apart, or the secrets in a restored copy
are unreadable (the console then asks for them again).
"""

import asyncio
import logging
import os
import re
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from nexus3d.domain.clock import Clock
from nexus3d.settings import Settings

log = logging.getLogger(__name__)

PREFIX = "nexus3d-"
STAMP = "%Y%m%dT%H%M%SZ"
_NAME = re.compile(r"^nexus3d-(\d{8}T\d{6}Z)\.db$")


class BackupError(Exception):
    """A copy that could not be made or does not read back."""


def database_file(database_url: str) -> Path | None:
    """The file of a SQLite database URL; None for other databases or memory."""
    if not database_url.startswith("sqlite:///") or ":memory:" in database_url:
        return None
    return Path(database_url.removeprefix("sqlite:///").split("?", 1)[0])


def _check(path: Path) -> None:
    connection = sqlite3.connect(path)
    try:
        result = connection.execute("PRAGMA integrity_check").fetchone()
    except sqlite3.DatabaseError as exc:
        raise BackupError(f"{path.name} is not a readable database") from exc
    finally:
        connection.close()
    if not result or result[0] != "ok":
        raise BackupError(f"{path.name} failed the integrity check")


def backup(database: Path, directory: Path, now: datetime) -> Path:
    """One consistent, checked copy of ``database`` in ``directory``."""
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = directory / f"{PREFIX}{now.astimezone(UTC).strftime(STAMP)}.db"
    part = target.with_suffix(".part")
    part.unlink(missing_ok=True)
    source = sqlite3.connect(database)
    copy = sqlite3.connect(part)
    try:
        with copy:
            source.backup(copy)
    finally:
        copy.close()
        source.close()
    os.chmod(part, 0o600)
    try:
        _check(part)
    except BackupError:
        part.unlink(missing_ok=True)
        raise
    os.replace(part, target)
    return target


def copies(directory: Path) -> list[tuple[datetime, Path]]:
    """The copies in ``directory``, oldest first."""
    if not directory.is_dir():
        return []
    found = []
    for path in directory.iterdir():
        if match := _NAME.match(path.name):
            found.append((datetime.strptime(match.group(1), STAMP).replace(tzinfo=UTC), path))
    return sorted(found)


def prune(directory: Path, keep: int) -> list[Path]:
    """Delete all but the newest ``keep`` copies; the deleted ones."""
    old = [path for _, path in copies(directory)[: -keep or None]] if keep > 0 else []
    for path in old:
        path.unlink(missing_ok=True)
    return old


def restore(copy: Path, database: Path, now: datetime) -> Path:
    """Put ``copy`` in place of ``database`` (the console must be stopped). The current
    database is kept next to it first; returns where."""
    _check(copy)
    kept = database.with_name(
        f"{database.name}.before-restore-{now.astimezone(UTC).strftime(STAMP)}"
    )
    if database.exists():
        source = sqlite3.connect(database)
        target = sqlite3.connect(kept)
        try:
            with target:
                source.backup(target)
        finally:
            target.close()
            source.close()
        os.chmod(kept, 0o600)
    for suffix in ("-wal", "-shm"):
        Path(f"{database}{suffix}").unlink(missing_ok=True)
    part = database.with_name(f"{database.name}.restoring")
    shutil.copyfile(copy, part)
    os.chmod(part, 0o600)
    os.replace(part, database)
    return kept


class BackupService:
    """Makes a copy when the newest one is older than the interval, and prunes."""

    def __init__(
        self, database: Path, directory: Path, clock: Clock, *, interval_hours: float, keep: int
    ) -> None:
        self.database = database
        self.directory = directory
        self._clock = clock
        self._interval = interval_hours * 3600
        self._keep = keep

    def due(self) -> bool:
        found = copies(self.directory)
        if not found:
            return True
        return (self._clock.now() - found[-1][0]).total_seconds() >= self._interval

    def run_once(self) -> Path | None:
        if not self.due():
            return None
        path = backup(self.database, self.directory, self._clock.now())
        prune(self.directory, self._keep)
        log.info("database copied to %s", path)
        return path

    async def run_forever(self) -> None:
        while True:
            try:
                await asyncio.to_thread(self.run_once)
            except (OSError, sqlite3.Error, BackupError) as exc:
                log.error("database copy failed: %s", exc)
            await asyncio.sleep(min(self._interval, 3600))


def backup_service(settings: Settings, clock: Clock) -> BackupService | None:
    """The service for the configured database, or None (not SQLite, or switched off)."""
    database = database_file(settings.database_url)
    if database is None or settings.backup_interval_hours <= 0:
        return None
    directory = settings.backup_dir or database.parent / "backups"
    return BackupService(
        database,
        directory,
        clock,
        interval_hours=settings.backup_interval_hours,
        keep=settings.backup_keep,
    )
