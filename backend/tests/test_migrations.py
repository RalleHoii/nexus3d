from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

import nexus3d.inventory.models  # noqa: F401
from nexus3d.db import Base, create_db_engine, run_migrations


def test_migrations_match_models(database_url: str) -> None:
    engine = create_db_engine(database_url)
    run_migrations(engine)

    with engine.connect() as connection:
        diff = compare_metadata(MigrationContext.configure(connection), Base.metadata)

    assert diff == []
    engine.dispose()


def test_sqlite_runs_in_wal_mode(database_url: str) -> None:
    engine = create_db_engine(database_url)
    with engine.connect() as connection:
        mode = connection.exec_driver_sql("PRAGMA journal_mode").scalar()
    assert mode == "wal"
    engine.dispose()
