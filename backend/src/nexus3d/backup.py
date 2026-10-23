"""Automatic copies of the SQLite database (phase 2 plan §9.2).

A copy is made with SQLite's online backup API, so it is consistent while the console
runs and writes, then checked (``PRAGMA integrity_check``) before it gets its final
name. Copies go to ``backups/`` next to the database (directory 0700, files 0600, also
while they are written), the newest ``keep`` stay.

The secret key (ADR 0022) is deliberately not part of a copy: whoever has a copy and the
key reads every sealed secret. Keep the key apart, or the secrets in a restored copy
are unreadable (the console then asks for them again).
"""

import asyncio
import logging
import os
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from nexus3d.db import known_revisions
from nexus3d.domain.clock import Clock
from nexus3d.settings import Settings

log = logging.getLogger(__name__)

PREFIX = "nexus3d-"
STAMP = "%Y%m%dT%H%M%SZ"
_NAME = re.compile(r"^nexus3d-(\d{8}T\d{6}Z)\.db$")
_PART = re.compile(r"^nexus3d-\d{8}T\d{6}Z\.part$")
SKEW = timedelta(minutes=5)
"""A copy dated later than now by more than this was made with a wrong clock."""


class BackupError(Exception):
    """A copy that could not be made, read back or put in place."""


def database_file(database_url: str) -> Path | None:
    """The file of a SQLite database URL; None for other databases or memory."""
    if not database_url.startswith("sqlite:///") or ":memory:" in database_url:
        return None
    return Path(database_url.removeprefix("sqlite:///").split("?", 1)[0])


def _read_only(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def _new_private(path: Path) -> None:
    """An empty file only the owner can read, created before anything is written."""
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))


def _check(path: Path) -> None:
    """A readable database that passes the integrity check."""
    try:
        connection = _read_only(path)
        try:
            result = connection.execute("PRAGMA integrity_check").fetchone()
        finally:
            connection.close()
    except sqlite3.DatabaseError as exc:
        raise BackupError(f"{path.name} is not a readable database") from exc
    if not result or result[0] != "ok":
        raise BackupError(f"{path.name} failed the integrity check")


def _check_copy(path: Path) -> None:
    """A sound copy of a Nexus3d database at a schema revision this version knows."""
    if path.stat().st_size == 0:
        raise BackupError(f"{path.name} is empty")
    _check(path)
    connection = _read_only(path)
    try:
        row = connection.execute("SELECT version_num FROM alembic_version").fetchone()
    except sqlite3.DatabaseError:
        row = None
    finally:
        connection.close()
    if row is None:
        raise BackupError(f"{path.name} is not a Nexus3d database")
    if row[0] not in known_revisions():
        raise BackupError(
            f"{path.name} is at schema revision {row[0]!r}, which this version does not "
            "know: it is from a newer release"
        )


def backup(database: Path, directory: Path, now: datetime) -> Path:
    """One consistent, checked copy of ``database`` in ``directory``."""
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(directory, 0o700)
    target = directory / f"{PREFIX}{now.astimezone(UTC).strftime(STAMP)}.db"
    part = target.with_suffix(".part")
    part.unlink(missing_ok=True)
    _new_private(part)
    try:
        source = sqlite3.connect(database)
        copy = sqlite3.connect(part)
        try:
            with copy:
                source.backup(copy)
            # The console's database is in WAL mode, and a copy inherits it: one file
            # on its own instead, with no -wal or -shm beside it.
            copy.execute("PRAGMA journal_mode=DELETE")
        finally:
            copy.close()
            source.close()
        _check(part)
        os.replace(part, target)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return target


def copies(directory: Path) -> list[tuple[datetime, Path]]:
    """The copies in ``directory`` (regular files with a valid stamp), oldest first."""
    if not directory.is_dir():
        return []
    found = []
    for path in directory.iterdir():
        match = _NAME.match(path.name)
        if not match or path.is_symlink() or not path.is_file():
            continue
        try:
            stamp = datetime.strptime(match.group(1), STAMP).replace(tzinfo=UTC)
        except ValueError:
            continue
        found.append((stamp, path))
    return sorted(found)


def prune(directory: Path, keep: int, now: datetime) -> list[Path]:
    """Delete all but the newest ``keep`` copies, and parts left by failed ones; the
    deleted copies. A copy dated in the future (a wrong clock) counts as the oldest."""
    if directory.is_dir():
        for path in directory.iterdir():
            if _PART.match(path.name) and not path.is_symlink():
                path.unlink(missing_ok=True)

    def age(item: tuple[datetime, Path]) -> datetime:
        return item[0] if item[0] <= now + SKEW else datetime.min.replace(tzinfo=UTC)

    ordered = sorted(copies(directory), key=age)
    old = [path for _, path in ordered[: -keep or None]] if keep > 0 else []
    for path in old:
        path.unlink(missing_ok=True)
    return old


def _not_in_use(database: Path) -> None:
    """The console keeps its database in WAL mode while it runs; leaving that mode
    needs the only connection, so this fails while anything else has it open."""
    try:
        connection = sqlite3.connect(database, timeout=0)
        try:
            mode = connection.execute("PRAGMA journal_mode=DELETE").fetchone()
        finally:
            connection.close()
    except sqlite3.OperationalError:
        mode = None
    if not mode or str(mode[0]).lower() != "delete":
        raise BackupError("the database is in use: stop the console first")


def restore(copy: Path, database: Path, now: datetime) -> Path:
    """Put ``copy`` in place of ``database``. Refused while the console runs, and for
    anything but a sound copy of a Nexus3d database this version knows. The current
    database is kept next to it first; returns where."""
    _check_copy(copy)
    kept = database.with_name(
        f"{database.name}.before-restore-{now.astimezone(UTC).strftime(STAMP)}"
    )
    if database.exists():
        _not_in_use(database)
        _new_private(kept)
        source = sqlite3.connect(database)
        target = sqlite3.connect(kept)
        try:
            with target:
                source.backup(target)
        finally:
            target.close()
            source.close()
    for suffix in ("-wal", "-shm"):
        Path(f"{database}{suffix}").unlink(missing_ok=True)
    part = database.with_name(f"{database.name}.restoring")
    part.unlink(missing_ok=True)
    _new_private(part)
    source = _read_only(copy)
    target = sqlite3.connect(part)
    try:
        with target:
            source.backup(target)
    finally:
        target.close()
        source.close()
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
        now = self._clock.now()
        found = copies(self.directory)
        sound = [c for c in found if c[0] <= now + SKEW]
        if len(sound) < len(found):
            log.warning("a database copy in %s is dated in the future", self.directory)
        if not sound:
            return True
        return (now - sound[-1][0]).total_seconds() >= self._interval

    def run_once(self) -> Path | None:
        if not self.due():
            return None
        path = backup(self.database, self.directory, self._clock.now())
        prune(self.directory, self._keep, self._clock.now())
        log.info("database copied to %s", path)
        return path

    async def run_forever(self) -> None:
        while True:
            try:
                await asyncio.to_thread(self.run_once)
            except Exception:
                log.exception("database copy failed")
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
