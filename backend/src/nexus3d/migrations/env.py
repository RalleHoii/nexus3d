from alembic import context
from sqlalchemy import Connection, engine_from_config, pool

import nexus3d.inventory.models  # noqa: F401  (registers tables on Base.metadata)
from nexus3d.db import Base

config = context.config
target_metadata = Base.metadata


def _run(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=True,  # SQLite needs batch mode for ALTER TABLE
    )
    # The caller (nexus3d.db.migration_connection) owns the transaction.
    context.run_migrations()


connection = config.attributes.get("connection")
if connection is not None:
    _run(connection)
else:
    engine = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    from nexus3d.db import migration_connection

    with migration_connection(engine) as conn:
        _run(conn)
