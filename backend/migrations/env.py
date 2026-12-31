"""
Alembic environment for Pathfinder v2.

Two ways in:
- The app runs migrations itself at startup (app/migrate.py) and hands us its
  own open connection through config.attributes["connection"].
- From the command line (run inside backend/), e.g.
      alembic revision --autogenerate -m "add job.remote flag"
      alembic upgrade head
  which connects using DATABASE_URL, the same as the app.
"""
import asyncio
from logging.config import fileConfig

from sqlalchemy.engine import Connection

from alembic import context

from app.database import Base, get_async_database_url
import app.models  # noqa: F401  (registers every table on Base.metadata)

config = context.config
target_metadata = Base.metadata

# When the app calls us it already has an open connection, and its logging
# is already set up: only configure logging for command-line runs.
app_connection = config.attributes.get("connection")
if app_connection is None and config.config_file_name is not None:
    fileConfig(config.config_file_name)


def _configure(**kwargs) -> None:
    context.configure(
        target_metadata=target_metadata,
        compare_type=True,
        **kwargs,
    )


def run_migrations_offline() -> None:
    """Emit SQL to stdout instead of running it (alembic upgrade head --sql)."""
    _configure(
        url=get_async_database_url(),
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    _configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    # Reuse the app's engine so SSL settings (sslmode=require) apply the same way
    from app.database import engine

    async with engine.connect() as connection:
        await connection.run_sync(do_run_migrations)
        await connection.commit()
    await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
elif app_connection is not None:
    do_run_migrations(app_connection)
else:
    asyncio.run(run_async_migrations())
