"""Only an explicitly supplied connection may execute these migrations."""

from alembic import context
from matchwise_web.db.schema import metadata
from sqlalchemy.engine import Connection

connection = context.config.attributes.get("connection")
if context.is_offline_mode() or not isinstance(connection, Connection):
    raise RuntimeError("database: explicit migration connection required")

context.configure(
    connection=connection, target_metadata=metadata, compare_type=True, transactional_ddl=True
)
with context.begin_transaction():
    context.run_migrations()
