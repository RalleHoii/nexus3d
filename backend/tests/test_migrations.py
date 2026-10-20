from importlib import resources

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text

import nexus3d.inventory.models  # noqa: F401
from nexus3d.db import Base, create_db_engine, migration_connection, run_migrations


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


def test_table_rebuild_in_migration_keeps_dependent_rows(database_url: str) -> None:
    engine = create_db_engine(database_url)
    run_migrations(engine)
    day = "2026-01-01 00:00:00"
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO sources (id, name, kind, created_at) VALUES ('s1', 's', 'k', :d)"),
            {"d": day},
        )
        for rid in ("r1", "r2"):
            conn.execute(
                text(
                    "INSERT INTO resources (id, source_id, external_id, type, name, attributes,"
                    " first_seen_at, last_seen_at)"
                    " VALUES (:id, 's1', :id, 'host', :id, '{}', :d, :d)"
                ),
                {"id": rid, "d": day},
            )
        conn.execute(
            text(
                "INSERT INTO relations (id, source_id, from_id, to_id, type, origin)"
                " VALUES ('l1', 's1', 'r1', 'r2', 'runs_on', 'discovered')"
            )
        )

    with migration_connection(engine) as conn:
        ops = Operations(MigrationContext.configure(conn))
        with ops.batch_alter_table("resources", recreate="always"):
            pass

    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM relations")).scalar() == 1
        assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1
    engine.dispose()


def test_upgrade_keeps_existing_rows(database_url: str) -> None:
    engine = create_db_engine(database_url)
    config = Config()
    config.set_main_option("script_location", str(resources.files("nexus3d") / "migrations"))
    with migration_connection(engine) as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0002")
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO sources (id, name, kind, created_at) VALUES ('s1', 's', 'k', :d)"),
            {"d": "2026-01-01 00:00:00"},
        )
        conn.execute(
            text(
                "INSERT INTO resources (id, source_id, external_id, type, name, attributes,"
                " first_seen_at, last_seen_at)"
                " VALUES ('r1', 's1', 'r1', 'host', 'r1', '{}', :d, :d)"
            ),
            {"d": "2026-01-01 00:00:00"},
        )

    run_migrations(engine)

    with engine.connect() as conn:
        assert conn.execute(text("SELECT last_simulated FROM resources")).scalar() == 0
    engine.dispose()
