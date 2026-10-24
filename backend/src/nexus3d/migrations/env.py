from alembic import context
from sqlalchemy import Connection, engine_from_config, pool

# Importing the model modules registers their tables on Base.metadata.
import nexus3d.agents.models
import nexus3d.alerts.models
import nexus3d.audit.models
import nexus3d.auth.models
import nexus3d.chat.models
import nexus3d.diagnosis.models
import nexus3d.history.models
import nexus3d.incidents.models
import nexus3d.inventory.models
import nexus3d.preferences.models
import nexus3d.proposals.models
import nexus3d.tools.models  # noqa: F401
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
