"""Database engine, session factory and migrations (SQLite, ADR 0003)."""

import contextlib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from enum import StrEnum
from importlib import resources
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, DateTime, Engine, Enum, create_engine, event
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import ConnectionPoolEntry
from sqlalchemy.types import TypeDecorator


class Base(DeclarativeBase):
    pass


class UTCDateTime(TypeDecorator[datetime]):
    """Stores UTC; rejects naive datetimes and returns timezone-aware ones.

    SQLite has no timezone support, so values are stored as naive UTC.
    """

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetime; use timezone-aware UTC")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        return None if value is None else value.replace(tzinfo=UTC)


def str_enum[E: StrEnum](enum: type[E]) -> Enum:
    """Column type storing enum *values* (not names) as plain validated strings."""
    return Enum(
        enum,
        native_enum=False,
        create_constraint=False,
        length=32,
        values_callable=lambda members: [m.value for m in members],
        validate_strings=True,
    )


def _sqlite_pragmas(dbapi_connection: DBAPIConnection, _record: ConnectionPoolEntry) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.close()


def create_db_engine(url: str) -> Engine:
    if url.startswith("sqlite:///") and not url.startswith("sqlite:///:memory:"):
        path = Path(url.removeprefix("sqlite:///"))
        path.parent.mkdir(parents=True, exist_ok=True)
        # Password hashes and sealed secrets: readable by Nexus3d only, also for
        # databases made before it created its files that way.
        for name in (path.name, f"{path.name}-wal", f"{path.name}-shm"):
            with contextlib.suppress(OSError):
                (path.parent / name).chmod(0o600)
    is_sqlite = url.startswith("sqlite")
    # Sessions are used from FastAPI's thread pool; SQLAlchemy's pool serialises access.
    engine = create_engine(url, connect_args={"check_same_thread": False} if is_sqlite else {})
    if is_sqlite:
        event.listen(engine, "connect", _sqlite_pragmas)
    return engine


@contextmanager
def migration_connection(engine: Engine) -> Iterator[Connection]:
    """Connection for schema changes, inside one transaction.

    On SQLite, Alembic's batch mode rebuilds tables (copy, drop, rename). With
    foreign keys enabled, dropping the old table would fire ``ON DELETE CASCADE``
    and silently delete dependent rows, so they are disabled for the duration
    and integrity is checked before committing.
    """
    sqlite = engine.dialect.name == "sqlite"
    with engine.connect() as connection:
        if sqlite:
            # Only effective outside a transaction.
            connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
            connection.commit()
        try:
            with connection.begin():
                yield connection
                if sqlite:
                    violations = connection.exec_driver_sql("PRAGMA foreign_key_check").all()
                    if violations:
                        raise RuntimeError(f"foreign key violations after migration: {violations}")
        finally:
            if sqlite:
                connection.exec_driver_sql("PRAGMA foreign_keys=ON")
                connection.commit()


def _alembic() -> Config:
    config = Config()
    config.set_main_option("script_location", str(resources.files("nexus3d") / "migrations"))
    return config


def known_revisions() -> set[str]:
    """Every schema revision this version knows (a database at another one is from a
    newer release, or not Nexus3d's)."""
    return {r.revision for r in ScriptDirectory.from_config(_alembic()).walk_revisions()}


def head_revision() -> str:
    """The schema revision this version brings a database to."""
    head = ScriptDirectory.from_config(_alembic()).get_current_head()
    if head is None:
        raise RuntimeError("no schema revisions")
    return head


def run_migrations(engine: Engine) -> None:
    config = _alembic()
    with migration_connection(engine) as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


SessionFactory = sessionmaker[Session]


def create_session_factory(engine: Engine) -> SessionFactory:
    return sessionmaker(engine, expire_on_commit=False)


@contextmanager
def transaction(factory: SessionFactory) -> Iterator[Session]:
    with factory() as session, session.begin():
        yield session
