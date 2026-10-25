"""Automatic copies of the SQLite database (phase 2 plan §9.2).

A copy is made with SQLite's online backup API, so it is consistent while the console
runs and writes, then checked (``PRAGMA integrity_check``) before it gets its final
name. Copies go to ``backups/`` next to the database or a folder set in the console
(created 0700; files 0600, also while they are written), the newest ``keep`` stay. One
copy of a database at a time, also between the console and ``nexus3d backup``.

The secret key (ADR 0022) is deliberately not part of a copy: whoever has a copy and the
key reads every sealed secret. Keep the key apart, or the secrets in a restored copy
are unreadable (the console then asks for them again).
"""

import asyncio
import contextlib
import fcntl
import logging
import os
import re
import sqlite3
import tempfile
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote

from nexus3d.config import ExportedBackup
from nexus3d.db import head_revision, known_revisions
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
    # Quoted: a "#" or "?" in the path would end the file name of the URI.
    return sqlite3.connect(f"file:{quote(str(path))}?mode=ro", uri=True)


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


def backup(database: Path, directory: Path, now: datetime, name: str | None = None) -> Path:
    """One consistent, checked copy of ``database`` in ``directory``; ``name``: another
    file name than the rotating copies' one."""
    # Nexus3d's own folders are private: the default one next to the database, and one
    # it creates. A folder chosen in the console that exists already (a share, a mount)
    # keeps its permissions; the copies in it are 0600 anyway.
    if not directory.exists():
        directory.mkdir(mode=0o700, parents=True)
        os.chmod(directory, 0o700)
    elif directory == database.parent / "backups":
        os.chmod(directory, 0o700)
    target = directory / (name or f"{PREFIX}{now.astimezone(UTC).strftime(STAMP)}.db")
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


@contextlib.contextmanager
def _one_copy_at_a_time(database: Path) -> Iterator[None]:
    """Held while a copy of ``database`` is made and pruned, across processes: one copy
    must not prune the other's part. The lock file stays next to the database."""
    lock = database.with_name(f"{database.name}.copy-lock")
    handle = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield
    finally:
        os.close(handle)  # releases the lock


def copy_and_prune(database: Path, directory: Path, keep: int, clock: Clock) -> Path:
    """One copy now, then all but the newest ``keep`` deleted; used by the console and
    ``nexus3d backup`` alike."""
    with _one_copy_at_a_time(database):
        path = backup(database, directory, clock.now())
        prune(directory, keep, clock.now())
    return path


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


def usable_directory(directory: Path) -> Path:
    """The folder, created (0700) if missing and checked by writing into it and listing
    it; or BackupError saying why not."""
    if directory.exists() and not directory.is_dir():
        raise BackupError(f"{directory} is not a folder")
    try:
        if not directory.exists():
            directory.mkdir(mode=0o700, parents=True)
        handle, probe = tempfile.mkstemp(prefix=".nexus3d-write-test-", dir=directory)
        os.close(handle)
        os.unlink(probe)
        copies(directory)  # the copies must also be found again, to be pruned
    except OSError as exc:
        reason = exc.strerror or type(exc).__name__
        raise BackupError(f"{directory} cannot be written ({reason})") from None
    return directory


def failure_reason(exc: BaseException) -> str:
    """A failure in a few words, without paths or contents."""
    if isinstance(exc, BackupError):
        return str(exc)
    if isinstance(exc, PermissionError):
        return "permission denied"
    if isinstance(exc, OSError) and exc.errno == 28:
        return "no space left"
    if isinstance(exc, sqlite3.Error) and getattr(exc, "sqlite_errorcode", None) == (
        sqlite3.SQLITE_FULL
    ):
        return "no space left"
    if isinstance(exc, sqlite3.Error):
        return "the database could not be read"
    return type(exc).__name__


class BackupService:
    """Makes a copy when the newest one is older than the interval, and prunes. The
    settings can change while it runs (``configure``)."""

    def __init__(
        self, database: Path, directory: Path, clock: Clock, *, interval_hours: float, keep: int
    ) -> None:
        self.database = database
        self.directory = directory
        self.interval_hours = interval_hours
        """0: no automatic copies (copies by hand still work)."""
        self.keep = keep
        self._clock = clock
        self.last_at: datetime | None = None
        self.last_error: str | None = None
        self._changed = asyncio.Event()
        self._copying = threading.Lock()
        """One copy at a time: the schedule and "Copy now" would share a file name."""

    def configure(self, directory: Path, interval_hours: float, keep: int) -> None:
        if (directory, interval_hours, keep) != (self.directory, self.interval_hours, self.keep):
            self.directory, self.interval_hours, self.keep = directory, interval_hours, keep
            self._changed.set()

    def due(self) -> bool:
        if self.interval_hours <= 0:
            return False
        now = self._clock.now()
        found = copies(self.directory)
        sound = [c for c in found if c[0] <= now + SKEW]
        if len(sound) < len(found):
            log.warning("a database copy in %s is dated in the future", self.directory)
        if not sound:
            return True
        return (now - sound[-1][0]).total_seconds() >= self.interval_hours * 3600

    def copy_now(self) -> Path:
        """One copy whatever the schedule, then prune; records how it went."""
        with self._copying:
            return self._copy()

    def _copy(self) -> Path:
        directory, keep = self.directory, self.keep  # one folder, also if changed meanwhile
        try:
            path = copy_and_prune(self.database, directory, keep, self._clock)
        except Exception as exc:
            self.last_error = failure_reason(exc)
            raise
        self.last_at, self.last_error = self._clock.now(), None
        log.info("database copied to %s", path)
        return path

    def run_once(self) -> Path | None:
        with self._copying:
            return self._copy() if self.due() else None

    async def run_forever(self) -> None:
        while True:
            # Cleared first: a change made while the copy runs wakes the next look.
            self._changed.clear()
            try:
                await asyncio.to_thread(self.run_once)
            except Exception:
                log.exception("database copy failed")
            # Look again within the hour, or at once when the settings change.
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._changed.wait(), 3600)


def effective_backup(
    settings: Settings, preference: ExportedBackup, directory: str | None, pinned: bool
) -> tuple[Path, float, int] | None:
    """Folder, interval and number kept: the operator's (environment) if set, else
    the console's. None when the database is not a SQLite file."""
    database = database_file(settings.database_url)
    if database is None:
        return None
    if pinned:
        folder = settings.backup_dir or database.parent / "backups"
        return folder, settings.backup_interval_hours, settings.backup_keep
    folder = Path(directory) if directory else database.parent / "backups"
    return folder, preference.interval_hours, preference.keep


def backup_pinned(settings: Settings) -> bool:
    """Whether the operator fixed the copies through the environment."""
    return bool({"backup_interval_hours", "backup_keep", "backup_dir"} & settings.model_fields_set)


def backup_service(settings: Settings, clock: Clock) -> BackupService | None:
    """The service for the configured database (None if it is not a SQLite file), as
    the environment sets it; the console's settings follow (``configure``)."""
    database = database_file(settings.database_url)
    if database is None:
        return None
    directory = settings.backup_dir or database.parent / "backups"
    return BackupService(
        database,
        directory,
        clock,
        interval_hours=settings.backup_interval_hours,
        keep=settings.backup_keep,
    )


class NewerDatabaseError(RuntimeError):
    """The database is from a newer release of Nexus3d."""


def before_upgrade(database_url: str, directory: Path | None, now: datetime) -> Path | None:
    """Before the schema changes: a checked copy of the database, kept apart from the
    rotating copies (product review: upgrades were not reversible). A database from a
    newer release is refused with a clear message instead of a migration traceback, and
    so is an upgrade without a copy (BackupError saying why).
    Returns the copy, or None when nothing changes (new database, already current)."""
    database = database_file(database_url)
    if database is None or not database.exists() or database.stat().st_size == 0:
        return None
    try:
        connection = _read_only(database)
        try:
            row = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        finally:
            connection.close()
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc):
            return None  # no schema yet
        raise BackupError(
            f"The database {database} could not be read before upgrading it ({exc}); "
            "it was not changed."
        ) from exc
    except sqlite3.DatabaseError as exc:
        raise BackupError(f"{database} is not a readable database ({exc})") from exc
    if row is None or row[0] == head_revision():
        return None
    if row[0] not in known_revisions():
        raise NewerDatabaseError(
            f"The database {database} is from a newer Nexus3d (schema {row[0]}). Start that "
            "version again, or restore a copy made for this one (nexus3d restore)."
        )
    target_dir = directory or database.parent / "backups"
    name = f"nexus3d-before-upgrade-{row[0]}-{now.astimezone(UTC).strftime(STAMP)}.db"
    try:
        with _one_copy_at_a_time(database):
            return backup(database, target_dir, now, name)
    except (BackupError, OSError, sqlite3.Error) as exc:
        raise BackupError(
            f"No copy of the database could be made in {target_dir} before upgrading it "
            f"({failure_reason(exc)}), so it was not changed. Free some space, or choose "
            "a writable folder with NEXUS3D_BACKUP_DIR."
        ) from exc
